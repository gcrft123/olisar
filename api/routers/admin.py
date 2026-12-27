"""Admin config endpoints. Everything per-server is scoped to the guild named in
the ``X-Guild-Id`` header (authorized by ``require_guild_admin``) and read live by
the bot from the same SQLite DB (WAL) — so a save takes effect on the next reply /
scan, no restart. Account- and global-scope routes (me, models, keys, guilds) use
``require_admin``."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import func, select
from sqlalchemy.orm import defer

from api.auth.deps import GuildContext, require_admin, require_guild_admin, require_operator
from api.botinfo import bot_name
from api.trust import is_local_request
from api.schemas import (
    ApiKeysIn,
    BillingIn,
    ChannelModeIn,
    CloudflareCheckIn,
    ConfigIn,
    ExtensionToggleIn,
    FactIn,
    GeminiCheckIn,
    PersonaIn,
    ProactivityIn,
    SandboxChatIn,
)
from olisar import discord_app, guild_approval, key_checks, runtime_config, runtime_keys, toolpin
from olisar.audit import record_audit
from olisar.config import settings
from olisar.memory.purge import wipe_brain
from olisar.db.engine import session_scope
from olisar.db.models import (
    AdminUser,
    AppConfig,
    AppSecret,
    ChannelAllowlist,
    ChannelMode,
    GeminiUsage,
    Guild,
    GuildChannelInfo,
    ExtensionState,
    GuildConfig,
    GuildFact,
    GuildRole,
    Persona,
    ProactivityConfig,
    ProactivityLevel,
    UserMemory,
    UserProfile,
)
from olisar.gemini import spend
from olisar.gemini import tier as gemini_tier
from olisar.routing import enabled as routing_enabled
from olisar.routing import state as routing_state
from olisar.gemini.models import AUTO, RANKED, RANKED_NAMES, is_alias
from olisar.gemini.quota import quota_day
from olisar.gemini.rate_limiter import current_key
from olisar.messages import DEFAULT_COMMAND_MESSAGES, PLACEHOLDERS
from olisar.persona import SERVER_TYPES

router = APIRouter(prefix="/api", tags=["admin"])
log = logging.getLogger("olisar.api.admin")


def _apply(obj, data: dict) -> None:
    for field, value in data.items():
        setattr(obj, field, value)


@router.get("/me")
async def me(request: Request, admin: AdminUser = Depends(require_admin)):
    return {
        "id": str(admin.discord_user_id),
        "username": admin.username,
        "granted_via": admin.granted_via.value,
        "bot_name": bot_name(request),
    }


@router.get("/guilds")
async def get_guilds(admin: AdminUser = Depends(require_admin)):
    """The servers this admin may manage: every guild Olisar is in if allowlisted,
    otherwise the ones where they have Manage Server. Drives the dashboard switcher.
    Servers waiting for the operator's approval aren't among them."""
    managed = set(admin.managed_guild_ids or [])
    async with session_scope() as session:
        rows = (
            await session.scalars(
                select(Guild)
                .where(Guild.active.is_(True), Guild.approved.is_(True))
                .order_by(Guild.name)
            )
        ).all()
    return [
        {"id": str(g.id), "name": g.name or str(g.id), "icon": g.icon}
        for g in rows
        if admin.is_allowlisted or str(g.id) in managed
    ]


@router.get("/guilds/pending")
async def pending_guilds(_: AdminUser = Depends(require_operator)):
    """Servers the bot was added to that wait for the operator's approval."""
    async with session_scope() as session:
        rows = (
            await session.scalars(
                select(Guild)
                .where(Guild.active.is_(True), Guild.approved.is_(False))
                .order_by(Guild.created_at)
            )
        ).all()
    return [{"id": str(g.id), "name": g.name or str(g.id), "icon": g.icon} for g in rows]


def _live_bot(request: Request):
    supervisor = getattr(request.app.state, "bot_supervisor", None)
    bot = getattr(supervisor, "bot", None) if supervisor is not None else None
    return bot if bot is not None and bot.is_ready() else None


@router.post("/guilds/{guild_id}/approve")
async def approve_guild(guild_id: int, request: Request, admin: AdminUser = Depends(require_operator)):
    """Let the bot work in a server someone else added it to."""
    if not await guild_approval.approve(guild_id):
        raise HTTPException(status_code=404, detail="the bot isn't in that server")
    async with session_scope() as session:
        await record_audit(session, actor=admin.discord_user_id, action="approve_guild",
                           target_type="guild", target_id=guild_id)
    bot = _live_bot(request)
    cog = bot.get_cog("Guilds") if bot is not None else None
    if cog is not None:
        await cog.approved(guild_id)
    return {"ok": True}


@router.post("/guilds/{guild_id}/leave")
async def leave_guild(guild_id: int, request: Request, admin: AdminUser = Depends(require_operator)):
    """Take the bot out of a server waiting for approval, instead of approving it."""
    async with session_scope() as session:
        row = await session.get(Guild, guild_id)
        if row is None or not row.active:
            raise HTTPException(status_code=404, detail="the bot isn't in that server")
        if row.approved:
            raise HTTPException(status_code=409, detail="that server is approved")
    bot = _live_bot(request)
    guild = bot.get_guild(guild_id) if bot is not None else None
    if guild is None:
        raise HTTPException(status_code=409, detail="the bot has to be online to leave a server")
    await guild.leave()
    async with session_scope() as session:
        await record_audit(session, actor=admin.discord_user_id, action="leave_guild",
                           target_type="guild", target_id=guild_id)
    return {"ok": True}


@router.get("/invite")
async def invite(admin: AdminUser = Depends(require_admin)):
    """The link that adds Olisar to a server. Only the owner can add a private bot, so
    for anyone else it's unavailable unless the bot is public."""
    app = await discord_app.application()
    client_id = (app or {}).get("id") or await runtime_config.discord_client_id()
    if not client_id:
        return {"url": "", "available": False}
    public = bool((app or {}).get("bot_public", True))
    return {"url": discord_app.invite_url(client_id), "available": public or admin.is_allowlisted}


@router.get("/models")
async def models(admin: AdminUser = Depends(require_admin)):
    """The ranked Gemini model fallback chain (best -> worst), without the -latest aliases:
    each is another name for a model already in the list."""
    return [{"name": m.name, "label": m.label} for m in RANKED if not is_alias(m.name)]


def _bot_avatar_url(request: Request) -> str:
    """The running bot's own avatar URL, or "" when it isn't up. Same source as the
    guild icon (``guild.icon.url``), just read live rather than synced to a column —
    there is one bot per install, so there is nothing to key a cache on."""
    supervisor = getattr(request.app.state, "bot_supervisor", None)
    bot = getattr(supervisor, "bot", None) if supervisor is not None else None
    if bot is None or not bot.is_ready() or bot.user is None:
        return ""
    try:
        return str(bot.user.display_avatar.url)
    except Exception:  # pragma: no cover — never break the persona read over an avatar
        return ""


@router.get("/persona")
async def get_persona(request: Request, gctx: GuildContext = Depends(require_guild_admin)):
    async with session_scope() as session:
        p = await session.get(Persona, gctx.guild_id)
        if p is None:
            raise HTTPException(status_code=404, detail="persona not initialized")
        return {
            "name": p.name,
            "system_prompt": p.system_prompt,
            "tone_notes": p.tone_notes,
            "desired_bio": p.desired_bio,
            "server_type": p.server_type,
            "slang_density": p.slang_density,
            # The console builds its picker from this rather than hard-coding a list the
            # backend would then have to keep agreeing with.
            "server_types": sorted(k for k in SERVER_TYPES if k),
            # The console previews command replies as they appear in Discord, which needs
            # the bot's real avatar. Read live off the in-process client (nothing stores
            # it); "" whenever the bot isn't running, and the UI falls back.
            "bot_avatar": _bot_avatar_url(request),
        }


@router.put("/persona")
async def put_persona(body: PersonaIn, gctx: GuildContext = Depends(require_guild_admin)):
    data = body.model_dump(exclude_unset=True)
    # An unrecognised server type would store fine and then contribute nothing to the
    # prompt — a setting that looks applied and isn't. Refuse it instead.
    if data.get("server_type") is not None and data["server_type"] not in SERVER_TYPES:
        raise HTTPException(
            status_code=400,
            detail=f"unknown server type {data['server_type']!r}",
        )
    async with session_scope() as session:
        p = await session.get(Persona, gctx.guild_id)
        if p is None:
            p = Persona(guild_id=gctx.guild_id)
            session.add(p)
        # What each changed field held before, so the Activity log can show it and an
        # overwritten system prompt can be put back. A chat edit records the same.
        changed = {k: v for k, v in data.items() if getattr(p, k, None) != v}
        before = {k: getattr(p, k, None) for k in changed}
        _apply(p, data)
        p.updated_by = gctx.admin.discord_user_id
        if changed:
            await record_audit(
                session, actor=gctx.admin.discord_user_id, action="update_persona",
                target_type="persona", target_id=gctx.guild_id, before=before, after=changed,
            )
    # The profile bio is the bot's bot-wide Application Description (About Me), so it
    # can only be driven by one persona — the home/target guild's. Apply it live when
    # that guild's persona is saved; other guilds keep the field as a stored draft.
    if "desired_bio" in data and settings.target_guild_id and gctx.guild_id == settings.target_guild_id:
        from olisar.discord_bio import apply_bot_bio
        from olisar.runtime_config import discord_token
        try:
            await apply_bot_bio(await discord_token(), data.get("desired_bio") or "")
        except Exception:
            log.exception("applying bot bio on persona save failed")
    return {"ok": True}


@router.post("/sandbox/chat")
async def sandbox_chat(body: SandboxChatIn, gctx: GuildContext = Depends(require_guild_admin)):
    """Enclosed test chat: generate a reply with the live persona, KB, and tools, but
    no memory — nothing is read from or written to the server's glossary/memory. The
    transcript is supplied by the client (server keeps no state)."""
    # Lazy import: the pipeline pulls in the whole bot stack; keep it off the API's
    # import path until an admin actually opens the test chat.
    from olisar.pipeline import generate_sandbox_reply

    msgs = [{"role": m.role, "content": m.content} for m in body.messages if m.content.strip()]
    if not msgs:
        raise HTTPException(status_code=400, detail="no messages")
    # Bound the transcript so an admin can't push an unbounded context at the model.
    msgs = msgs[-40:]
    route: dict = {}
    async with session_scope() as session:
        reply = await generate_sandbox_reply(
            session, guild_id=gctx.guild_id, messages=msgs, route_report=route
        )
    # Where model routing sent the reply (tier, model, why, cost), or null when the server
    # isn't routed. The test chat shows it under the reply.
    return {"reply": reply, "route": route or None}


@router.get("/config")
async def get_config(gctx: GuildContext = Depends(require_guild_admin)):
    async with session_scope() as session:
        c = await session.get(GuildConfig, gctx.guild_id)
        if c is None:
            raise HTTPException(status_code=404, detail="config not initialized")
        return {
            "name_triggers": c.name_triggers,
            "reply_in_dms": c.reply_in_dms,
            "default_model": c.default_model,
            "grounding_enabled": c.grounding_enabled,
            "grounding_daily_cap": c.grounding_daily_cap,
            "grounding_monthly_cap": c.grounding_monthly_cap,
            # Not a setting: which of the two caps above applies, by the key's tier.
            "gemini_tier": await _tier_or_none(),
            # Not settings either: whether Automatic routes on this install right now, and
            # the model it starts on when it doesn't.
            "routing": await routing_enabled(AUTO),
            "routing_head": settings.gemini_chat_model,
            "summary_token_threshold": c.summary_token_threshold,
            "glossary_mine_token_threshold": c.glossary_mine_token_threshold,
            "user_persona_msg_threshold": c.user_persona_msg_threshold,
            "context_message_limit": c.context_message_limit,
            "presence_tools_enabled": c.presence_tools_enabled,
            "silent_acks_enabled": c.silent_acks_enabled,
            "name_requires_address": c.name_requires_address,
            "see_other_bots": c.see_other_bots,
            "blocked_mentions": list(c.blocked_mentions or []),
            "allowed_role_ids": [str(r) for r in (c.allowed_role_ids or [])],
            "blocked_role_ids": [str(r) for r in (c.blocked_role_ids or [])],
            "member_portal_enabled": c.member_portal_enabled,
            "member_portal_show_persona": c.member_portal_show_persona,
            "pin_actions": list(c.pin_actions or []),
            # Not a setting — the condition the portal depends on. The console needs it to
            # explain why the toggle is unavailable rather than just disabling it.
            "remote_access_configured": await runtime_config.remote_access_configured(),
        }


def _same(old, new) -> bool:
    """Whether a stored config value already equals the submitted one. Role ids are stored
    as ints by older rows and strings by newer ones, so lists compare element-wise as text."""
    if isinstance(old, list) and isinstance(new, list):
        return [str(v) for v in old] == [str(v) for v in new]
    return old == new


@router.put("/config")
async def put_config(body: ConfigIn, gctx: GuildContext = Depends(require_guild_admin)):
    data = body.model_dump(exclude_unset=True)
    # Automatic or a model in the chain, as the console and the chat settings tools offer.
    # Anything else (Pro, say) would put every reply past model routing's Pro switch, caps
    # and budget cutoff, and a server admin isn't the one paying.
    model = data.get("default_model")
    if model is not None and model not in (AUTO, *RANKED_NAMES):
        raise HTTPException(status_code=400, detail=f"unknown model {model!r}")
    pin_actions = data.pop("pin_actions", None)
    if pin_actions is not None:
        unknown = sorted(set(pin_actions) - set(toolpin.ACTIONS))
        if unknown:
            raise HTTPException(status_code=400, detail=f"unknown PIN action {unknown[0]!r}")
    async with session_scope() as session:
        c = await session.get(GuildConfig, gctx.guild_id)
        if c is None:
            c = GuildConfig(guild_id=gctx.guild_id)
            session.add(c)
        # Only what actually changes is written and audited. Pages send more than they edit
        # (a stale tab sends everything it loaded), and applying a field that was already
        # stored rewrote whatever another admin had saved there in the meantime, and logged a
        # change nobody made: every Behavior save said "Changed what needs the PIN".
        changed = {k: v for k, v in data.items() if not _same(getattr(c, k, None), v)}
        # The member portal is for people who are not at this machine, and the console is
        # loopback-only until remote access is configured. Enabling it without that produces
        # a door whose URL no member can open, so refuse rather than store a setting that
        # lies. Only when it's being turned on: re-sending a stored True isn't a new door.
        if changed.get("member_portal_enabled") and not await runtime_config.remote_access_configured():
            raise HTTPException(
                status_code=400,
                detail="turn on remote access first — members can't reach a loopback-only console",
            )
        touched = False
        if pin_actions is not None:
            before = sorted(c.pin_actions or [])
            after = sorted(set(pin_actions))
            if after != before:
                # Its own audit entry, with what it replaced: switching the PIN off for an
                # action is a security change, and "Changed behavior settings" would bury it.
                c.pin_actions = after
                touched = True
                await record_audit(
                    session, actor=gctx.admin.discord_user_id, action="set_pin_actions",
                    target_type="guild_config", target_id=gctx.guild_id,
                    before={"pin_actions": before}, after={"pin_actions": after},
                )
        if changed:
            before = {k: getattr(c, k, None) for k in changed}
            _apply(c, changed)
            touched = True
            await record_audit(
                session, actor=gctx.admin.discord_user_id, action="update_config",
                target_type="guild_config", target_id=gctx.guild_id,
                before=before, after=changed,
            )
        if touched:
            c.version = (c.version or 1) + 1
    return {"ok": True}


@router.post("/clear-memory")
async def clear_memory(gctx: GuildContext = Depends(require_guild_admin)) -> dict:
    """Erase everything Olisar has *learned* about this server — conversation memory,
    summaries, the search index, remembered facts, the glossary, resource/feed snapshots,
    its read on each person, memory replays, and the knowledge base — while keeping its
    persona, behaviour, channel roles, and command replies. Irreversible; per-user opt-outs survive. (Replaces
    the old /self-destruct command; now driven from Settings → Bot behind a typed-phrase
    confirmation.)

    Only this server: DMs aren't any one server's, and usage stats are the whole install's
    (the daily web-search cap counts from them), so neither is Manage Server's to erase."""
    async with session_scope() as session:
        counts = await wipe_brain(session, guild_ids=[gctx.guild_id])
        await record_audit(
            session, actor=gctx.admin.discord_user_id, action="clear_memory",
            target_type="guild", target_id=gctx.guild_id, after=counts,
        )
    log.warning("memory cleared for guild %s by %s: %s", gctx.guild_id, gctx.admin.discord_user_id, counts)
    return {"ok": True, "counts": counts}


# ── API keys are global (one set powers the whole bot), so these stay session-only ──
_KEY_FIELDS = (
    "gemini_api_key",
    "cloudflare_account_id",
    "cloudflare_api_token",
    "uex_api_key",
)


@router.get("/keys")
async def get_keys(request: Request, admin: AdminUser = Depends(require_operator)):
    """Per-key status, plus a ``value`` that autofills the field from the operator's
    environment — but ONLY on a local (loopback) request, the same gate the setup
    wizard uses, so secrets are never sent to a remote (tunnel) browser."""
    local = is_local_request(request)
    async with session_scope() as session:
        row = await session.get(AppSecret, 1)
        return {
            f: {
                "dashboard": bool((getattr(row, f, "") or "") if row else ""),
                "env": bool(getattr(settings, f, "") or ""),
                "value": (getattr(settings, f, "") or "") if local else "",
            }
            for f in _KEY_FIELDS
        }


@router.put("/keys")
async def put_keys(body: ApiKeysIn, admin: AdminUser = Depends(require_operator)):
    """Store any non-empty submitted keys (blank fields are left unchanged)."""
    data = body.model_dump(exclude_unset=True)
    updates = {
        k: v.strip() for k, v in data.items()
        if k in _KEY_FIELDS and isinstance(v, str) and v.strip()
    }
    if updates:
        async with session_scope() as session:
            row = await session.get(AppSecret, 1)
            if row is None:
                row = AppSecret(id=1)
                session.add(row)
            for k, v in updates.items():
                setattr(row, k, v)
            await record_audit(
                session, actor=admin.discord_user_id, action="update_keys",
                target_type="app_secret", target_id=1,
                after={k: "***" for k in updates},  # never log the secret values
            )
        runtime_keys.invalidate()
        if "gemini_api_key" in updates:
            await _recheck_gemini()
    return {"ok": True}


async def _recheck_gemini() -> None:
    """After the Gemini key changes: make the new one the limiter's and ask Google which
    tier it's on, so the pages and the per-minute cap go on its answer, not the old key's."""
    try:
        await current_key()
        await gemini_tier.current(fresh=True)
    except Exception:  # noqa: BLE001 — the key is saved either way
        log.exception("couldn't learn the new Gemini key's tier")


@router.post("/keys/check/gemini")
async def check_gemini_key(body: GeminiCheckIn, admin: AdminUser = Depends(require_operator)):
    """Whether the Gemini key works: the one typed, or the saved one when nothing is.
    ``ok`` is null when Google couldn't be reached, and ``set`` false when there's no key.
    ``tier`` is ``"free"`` or ``"paid"`` (billing on) for a key that works, null when
    Google wouldn't say."""
    key = body.key.strip() or await runtime_keys.gemini_api_key()
    if not key:
        return {"set": False, "ok": False, "tier": None}
    try:
        ok = await key_checks.gemini(key)
    except key_checks.Unreachable:
        return {"set": True, "ok": None, "tier": None}
    # Asked afresh: whoever typed or opened the key may have just turned billing on or off.
    return {"set": True, "ok": ok, "tier": await gemini_tier.check(key, fresh=True) if ok else None}


async def _tier_or_none() -> str | None:
    try:
        return await gemini_tier.current()
    except Exception:  # noqa: BLE001 — a page that can't learn the tier still renders
        log.exception("couldn't learn the Gemini key's tier")
        return None


async def _billing() -> dict:
    budget = await spend.budget()
    tier = await _tier_or_none()
    at = gemini_tier.checked_at()
    switches = await routing_state.switches()
    return {
        "tier": tier,
        "checked_at": at.isoformat() if at else None,
        "monthly_budget_usd": budget.usd,
        "budget_action": budget.action,
        "gemini_images": budget.gemini_images,
        "routing_free": switches.free,
        "routing_paid": switches.paid,
        "routing_pro": switches.pro,
    }


@router.get("/billing")
async def get_billing(admin: AdminUser = Depends(require_operator)):
    """Whether the Gemini key has billing on, and the settings that only matter if it does:
    the monthly budget, what happens at it, and whether Gemini makes images."""
    return await _billing()


@router.put("/billing")
async def put_billing(body: BillingIn, admin: AdminUser = Depends(require_operator)):
    data = body.model_dump(exclude_unset=True, exclude_none=True)
    if data:
        async with session_scope() as session:
            row = await session.get(AppConfig, 1)
            if row is None:
                row = AppConfig(id=1)
                session.add(row)
            before = {k: getattr(row, k, None) for k in data}
            for k, v in data.items():
                setattr(row, k, v)
            await record_audit(
                session, actor=admin.discord_user_id, action="update_billing",
                target_type="app_config", target_id=1, before=before, after=data,
            )
        spend.invalidate()
        routing_state.invalidate()
    return await _billing()


@router.post("/keys/check/cloudflare")
async def check_cloudflare_key(body: CloudflareCheckIn, admin: AdminUser = Depends(require_operator)):
    """Whether the Cloudflare token can run Workers AI on the account, each typed value
    standing in for the saved one. With no account ID anywhere, it's looked up from the
    token; ``account_id`` comes back only then, so a saved one is never shown again."""
    token = body.token.strip() or await runtime_keys.cloudflare_api_token()
    if not token:
        return {"set": False, "ok": False, "problem": ""}
    account = body.account_id.strip() or await runtime_keys.cloudflare_account_id()
    try:
        result = await key_checks.cloudflare(token, account)
    except key_checks.Unreachable:
        return {"set": True, "ok": None, "problem": ""}
    if account:
        result.pop("account_id", None)
    return {"set": True, **result}


@router.delete("/keys/{field}")
async def clear_key(field: str, admin: AdminUser = Depends(require_operator)):
    """Clear one stored key so it falls back to .env (or off)."""
    if field not in _KEY_FIELDS:
        raise HTTPException(status_code=404, detail="unknown key")
    async with session_scope() as session:
        row = await session.get(AppSecret, 1)
        if row is not None and getattr(row, field, ""):
            setattr(row, field, "")
            await record_audit(
                session, actor=admin.discord_user_id, action="clear_key",
                target_type="app_secret", target_id=1, after={field: ""},
            )
    runtime_keys.invalidate()
    if field == "gemini_api_key":
        await _recheck_gemini()
    return {"ok": True}


@router.get("/messages")
async def get_messages(gctx: GuildContext = Depends(require_guild_admin)):
    """Per-command reply text: default, current override (if any), placeholders."""
    async with session_scope() as session:
        c = await session.get(GuildConfig, gctx.guild_id)
        custom = (c.command_messages if c and c.command_messages else {})
    return {
        key: {
            "default": default,
            "custom": custom.get(key),
            "placeholders": PLACEHOLDERS.get(key, []),
        }
        for key, default in DEFAULT_COMMAND_MESSAGES.items()
    }


@router.put("/messages")
async def put_messages(body: dict, gctx: GuildContext = Depends(require_guild_admin)):
    """Set/clear command-message overrides. A null/empty value reverts to default."""
    async with session_scope() as session:
        c = await session.get(GuildConfig, gctx.guild_id)
        if c is None:
            c = GuildConfig(guild_id=gctx.guild_id)
            session.add(c)
        current = dict(c.command_messages or {})
        for key, value in body.items():
            if key not in DEFAULT_COMMAND_MESSAGES:
                continue  # ignore unknown keys
            if value is None or (isinstance(value, str) and not value.strip()):
                current.pop(key, None)
            else:
                current[key] = value
        c.command_messages = current  # reassign so SQLAlchemy detects the change
        c.version = (c.version or 1) + 1
        await record_audit(
            session, actor=gctx.admin.discord_user_id, action="update_command_messages",
            target_type="guild_config", target_id=gctx.guild_id, after={"keys": list(body.keys())},
        )
    return {"ok": True}


@router.get("/proactivity")
async def get_proactivity(gctx: GuildContext = Depends(require_guild_admin)):
    async with session_scope() as session:
        p = await session.get(ProactivityConfig, gctx.guild_id)
        if p is None:
            raise HTTPException(status_code=404, detail="proactivity not initialized")
        return {
            "enabled": p.enabled,
            "level": p.level.value,
            "channel_cooldown_sec": p.channel_cooldown_sec,
            "user_cooldown_sec": p.user_cooldown_sec,
            "global_cooldown_sec": p.global_cooldown_sec,
            "confidence_threshold": p.confidence_threshold,
            "max_per_hour": p.max_per_hour,
            "quiet_hours": p.quiet_hours,
            "allowed_channels": p.allowed_channels,
            "reaction_enabled": p.reaction_enabled,
            "reaction_threshold": p.reaction_threshold,
            "reaction_cooldown_sec": p.reaction_cooldown_sec,
            "reaction_max_per_hour": p.reaction_max_per_hour,
        }


@router.put("/proactivity")
async def put_proactivity(body: ProactivityIn, gctx: GuildContext = Depends(require_guild_admin)):
    data = body.model_dump(exclude_unset=True)
    if "level" in data:
        try:
            data["level"] = ProactivityLevel(data["level"])
        except ValueError:
            raise HTTPException(status_code=400, detail="level must be off/low/med/high")
    async with session_scope() as session:
        p = await session.get(ProactivityConfig, gctx.guild_id)
        if p is None:
            p = ProactivityConfig(guild_id=gctx.guild_id)
            session.add(p)
        _apply(p, data)
        audit_after = {**data, "level": data["level"].value} if "level" in data else data
        await record_audit(
            session, actor=gctx.admin.discord_user_id, action="update_proactivity",
            target_type="proactivity_config", target_id=gctx.guild_id, after=audit_after,
        )
    return {"ok": True}


@router.get("/channels")
async def get_channels(gctx: GuildContext = Depends(require_guild_admin)) -> list[dict]:
    """Full channel roster (synced by the bot) with each channel's current mode."""
    guild = gctx.guild_id
    async with session_scope() as session:
        allow = (
            await session.scalars(
                select(ChannelAllowlist).where(ChannelAllowlist.guild_id == guild)
            )
        ).all()
        roster = (
            await session.scalars(
                select(GuildChannelInfo)
                .where(
                    GuildChannelInfo.guild_id == guild,
                    GuildChannelInfo.kind != "thread",  # threads inherit; not pickable
                )
                .order_by(GuildChannelInfo.position)
            )
        ).all()

    modes = {r.channel_id: r.mode.value for r in allow}
    if roster:
        out = [
            {
                "channel_id": str(c.channel_id),
                "name": c.name,
                "category": c.category,
                "mode": modes.pop(c.channel_id, "off"),
                "kind": c.kind,
                "indexed": c.index_enabled,
            }
            for c in roster
        ]
        out.extend(
            {"channel_id": str(cid), "name": str(cid), "category": "", "mode": mode, "indexed": True}
            for cid, mode in modes.items()
            if mode != "off"
        )
        return out
    return [
        {"channel_id": str(r.channel_id), "name": str(r.channel_id), "category": "", "mode": r.mode.value, "indexed": True}
        for r in allow
    ]


@router.put("/channels")
async def put_channel(body: ChannelModeIn, gctx: GuildContext = Depends(require_guild_admin)):
    from olisar.memory.writer import delete_channel_index, reindex_channel

    removed: int | None = None
    async with session_scope() as session:
        # The channel has to be one of this server's. X-Guild-Id only says which server the
        # caller administers, and a mode set here on another server's channel would pull that
        # channel's snapshots into this server's context. A channel the roster no longer has
        # (deleted in Discord) can still be changed when this server already has a row for it,
        # so a stale "resource" can be turned off.
        info = await session.get(GuildChannelInfo, body.channel_id)
        if info is not None:
            ours = info.guild_id == gctx.guild_id
        else:
            known = await session.scalar(
                select(ChannelAllowlist.id).where(
                    ChannelAllowlist.guild_id == gctx.guild_id,
                    ChannelAllowlist.channel_id == body.channel_id,
                )
            )
            ours = known is not None
        if not ours:
            raise HTTPException(status_code=404, detail="unknown channel")

        if body.mode is not None:
            try:
                mode = ChannelMode(body.mode)
            except ValueError:
                raise HTTPException(
                    status_code=400, detail="mode must be off/memory/respond/both/resource/feed"
                )
            row = await session.scalar(
                select(ChannelAllowlist).where(
                    ChannelAllowlist.guild_id == gctx.guild_id,
                    ChannelAllowlist.channel_id == body.channel_id,
                )
            )
            if row is None:
                row = ChannelAllowlist(
                    guild_id=gctx.guild_id, channel_id=body.channel_id,
                    added_by=gctx.admin.discord_user_id,
                )
                session.add(row)
            row.mode = mode
            await record_audit(
                session, actor=gctx.admin.discord_user_id, action="set_channel_mode",
                target_type="channel", target_id=body.channel_id, after={"mode": body.mode},
            )

        if body.indexed is not None:
            ci = await session.get(GuildChannelInfo, body.channel_id)
            if ci is None or ci.guild_id != gctx.guild_id:
                raise HTTPException(status_code=404, detail="unknown channel")
            ci.index_enabled = body.indexed
            if body.indexed:
                await reindex_channel(session, gctx.guild_id, body.channel_id)  # re-index its history
            else:
                removed = await delete_channel_index(session, gctx.guild_id, body.channel_id)
            await record_audit(
                session, actor=gctx.admin.discord_user_id, action="set_channel_indexing",
                target_type="channel", target_id=body.channel_id,
                after={"indexed": body.indexed, "removed": removed},
            )

    out: dict = {"ok": True}
    if removed is not None:
        out["removed"] = removed
    return out


@router.get("/roles")
async def get_roles(gctx: GuildContext = Depends(require_guild_admin)) -> list[dict]:
    """The guild's roles (synced by the bot), highest first — for the access picker."""
    async with session_scope() as session:
        rows = (
            await session.scalars(
                select(GuildRole)
                .where(GuildRole.guild_id == gctx.guild_id)
                .order_by(GuildRole.position.desc())
            )
        ).all()
    return [
        {"role_id": str(r.role_id), "name": r.name, "color": r.color, "position": r.position}
        for r in rows
    ]


@router.get("/profiles")
async def get_profiles(gctx: GuildContext = Depends(require_guild_admin)) -> list[dict]:
    """The private profiles Olisar has built of members in this server — roles, the
    impression synthesized from their messages, and remembered facts. Opted-out
    members are excluded. Sorted so members it's actually learned about come first."""
    async with session_scope() as session:
        # Columns, not mapped objects: a big server has thousands of both, and building the
        # objects took longer than reading the rows.
        profs = (
            await session.execute(
                select(
                    UserProfile.user_id, UserProfile.display_name, UserProfile.avatar,
                    UserProfile.roles, UserProfile.persona_summary,
                    UserProfile.messages_since_persona, UserProfile.first_seen,
                    UserProfile.last_seen,
                ).where(
                    UserProfile.guild_id == gctx.guild_id,
                    UserProfile.memory_opt_out.is_(False),
                )
            )
        ).all()
        mems = (
            await session.execute(
                select(
                    UserMemory.user_id, UserMemory.kind, UserMemory.content, UserMemory.created_at
                )
                .where(UserMemory.guild_id == gctx.guild_id)
                .order_by(UserMemory.salience.desc(), UserMemory.id)
            )
        ).all()

    by_user: dict[int, list] = {}
    for m in mems:
        by_user.setdefault(m.user_id, []).append(m)

    out = []
    for p in profs:
        out.append({
            "user_id": str(p.user_id),
            "display_name": p.display_name or str(p.user_id),
            "avatar": p.avatar or "",
            # id as well as name: the dashboard joins these against /api/roles to colour
            # each chip, and names are not unique in a Discord guild.
            "roles": [
                {"id": str(r.get("id") or ""), "name": r.get("name")}
                for r in (p.roles or [])
                if r.get("name")
            ],
            "impression": p.persona_summary or "",
            "messages_since_persona": p.messages_since_persona,
            "first_seen": p.first_seen.isoformat() if p.first_seen else None,
            "last_seen": p.last_seen.isoformat() if p.last_seen else None,
            "memories": [
                {
                    "kind": x.kind.value,
                    "content": x.content,
                    "created_at": x.created_at.isoformat() if x.created_at else None,
                }
                for x in by_user.get(p.user_id, ())
            ],
        })
    # Impressions first, then members it only remembers facts about, then the rest —
    # each tier most-recently-seen first.
    out.sort(
        key=lambda d: (bool(d["impression"]), bool(d["memories"]), d["last_seen"] or ""),
        reverse=True,
    )
    return out


@router.post("/profiles/{user_id}/impression")
async def build_impression(user_id: int, gctx: GuildContext = Depends(require_guild_admin)):
    """Build/refresh one member's impression on demand — from their last 60 messages,
    falling back to the all-channel index when conversation memory is thin."""
    from olisar.memory.personas import build_persona_now

    async with session_scope() as session:
        result = await build_persona_now(session, guild_id=gctx.guild_id, user_id=user_id)
        if result.get("ok"):
            await record_audit(
                session, actor=gctx.admin.discord_user_id, action="build_impression",
                target_type="user_profile", target_id=user_id,
            )
    return result


@router.get("/extensions")
async def get_extensions(gctx: GuildContext = Depends(require_guild_admin)):
    """The extension catalog (built-in + SDK) with this server's enabled state."""
    from olisar.db.models import ExtensionPackage
    from olisar.extensions import all_extensions, manifest_types, user_registry

    async with session_scope() as session:
        await user_registry.load(session)  # warm the SDK-extension cache
        states = {
            r.key: r.enabled
            for r in (
                await session.scalars(
                    select(ExtensionState).where(ExtensionState.guild_id == gctx.guild_id)
                )
            ).all()
        }
        # Without its source and compiled code: most of the row, and none of it is listed.
        listed = select(ExtensionPackage).options(
            defer(ExtensionPackage.source_ts), defer(ExtensionPackage.compiled_js)
        )
        pkgs = {p.key: p for p in (await session.scalars(listed)).all()}

    def _signed_by(pkg):
        if pkg is None or not pkg.publisher_key:
            return None
        from olisar.extensions import signing
        return signing.fingerprint(pkg.publisher_key)

    def _texts(value) -> list[str]:
        return [manifest_types.text(v) for v in value] if isinstance(value, list) else []

    # A manifest stored before manifests were type-checked can hold anything. What goes to
    # the console is read through manifest_types, so one bad row can't fail the listing
    # (the loader has already logged it once).
    def _entry(e):
        pkg = pkgs.get(e.key)
        manifest = pkg.manifest if pkg is not None and isinstance(pkg.manifest, dict) else {}
        return {
            "key": e.key,
            "name": e.name,
            "description": e.description,
            "category": e.category,
            "enabled": states.get(e.key, e.default_enabled),
            "default_enabled": e.default_enabled,
            "kind": pkg.kind if pkg else "builtin",  # SDK kind ("user"/"builtin"); Python = builtin
            "editable": bool(pkg and pkg.kind == "user"),  # "Custom" — deletable, gets the badge
            "user_modified": bool(pkg and pkg.user_modified),
            "has_code": pkg is not None,  # any SDK extension (built-in or user) is editable in-place
            # Provenance: where it came from (local | imported | marketplace) and, for an
            # imported package, the capabilities its author asked for vs. what was granted.
            "origin": (pkg.origin if pkg else "builtin"),
            "publisher": (pkg.publisher_name if pkg else None),
            "signed_by": _signed_by(pkg),
            "signature_verified": (pkg.signature_verified if pkg else None),
            # What the extension contributes — surfaced in the catalog detail panel.
            "tools": [t.declaration.name for t in e.tools],
            "commands": [
                manifest_types.text(c["name"])
                for c in manifest_types.objects_in(manifest.get("commands")) if c.get("name")
            ],
            "permissions": _texts(pkg.permissions) if pkg else [],
            "requested_permissions": _texts(pkg.requested_permissions) if pkg else [],
            "behavior": bool(e.system_note),
            "settings_schema": manifest_types.settings_schema(manifest),
        }

    return [_entry(e) for e in all_extensions()]


@router.put("/extensions")
async def put_extension(body: ExtensionToggleIn, gctx: GuildContext = Depends(require_guild_admin)):
    """Toggle one extension on/off for this server. Takes effect on the next reply.
    On an off→on transition, fires the extension's on_enable hook for this guild."""
    from olisar.extensions import get_extension, user_registry

    async with session_scope() as session:
        await user_registry.load(session)  # so SDK extensions resolve too
        ext = get_extension(body.key)
        if ext is None:
            raise HTTPException(status_code=404, detail="unknown extension")
        row = await session.get(ExtensionState, (gctx.guild_id, body.key))
        was_enabled = row.enabled if row is not None else ext.default_enabled
        if row is None:
            row = ExtensionState(guild_id=gctx.guild_id, key=body.key)
            session.add(row)
        row.enabled = body.enabled
        await record_audit(
            session, actor=gctx.admin.discord_user_id, action="toggle_extension",
            target_type="extension", target_id=body.key, after={"enabled": body.enabled},
        )
        if body.enabled and not was_enabled and ext.on_enable is not None:
            try:
                await ext.on_enable(session, gctx.guild_id)
            except Exception:
                log.exception("on_enable hook failed for extension %s", body.key)
    return {"ok": True}


@router.get("/extensions/{key}/settings")
async def get_extension_settings(key: str, gctx: GuildContext = Depends(require_guild_admin)):
    """Per-extension config (e.g. the welcome message's channel + prompt)."""
    from olisar.extensions import get_extension, user_registry

    async with session_scope() as session:
        await user_registry.load(session)
        if get_extension(key) is None:
            raise HTTPException(status_code=404, detail="unknown extension")
        row = await session.get(ExtensionState, (gctx.guild_id, key))
        return {"settings": (row.settings if row and row.settings else {})}


@router.put("/extensions/{key}/settings")
async def put_extension_settings(
    key: str, body: dict, gctx: GuildContext = Depends(require_guild_admin)
):
    """Merge new values into an extension's per-guild settings JSON."""
    from olisar.extensions import get_extension, user_registry

    async with session_scope() as session:
        await user_registry.load(session)
        if get_extension(key) is None:
            raise HTTPException(status_code=404, detail="unknown extension")
        row = await session.get(ExtensionState, (gctx.guild_id, key))
        if row is None:
            row = ExtensionState(guild_id=gctx.guild_id, key=key)
            session.add(row)
        row.settings = {**(row.settings or {}), **(body or {})}
        await record_audit(
            session, actor=gctx.admin.discord_user_id, action="update_extension_settings",
            target_type="extension", target_id=key, after=(body or {}),
        )
    return {"ok": True}


@router.get("/facts")
async def get_facts(gctx: GuildContext = Depends(require_guild_admin)) -> list[dict]:
    """The guild glossary — durable server lore Olisar carries into every reply."""
    async with session_scope() as session:
        rows = (
            await session.scalars(
                select(GuildFact)
                .where(GuildFact.guild_id == gctx.guild_id)
                .order_by(GuildFact.mentions.desc(), GuildFact.updated_at.desc())
            )
        ).all()
    return [
        {
            "id": r.id,
            "subject": r.subject,
            "fact": r.fact,
            "mentions": r.mentions,
            "updated_at": r.updated_at.isoformat() if r.updated_at else None,
        }
        for r in rows
    ]


@router.post("/facts")
async def add_fact(body: FactIn, gctx: GuildContext = Depends(require_guild_admin)):
    fact = body.fact.strip()
    if not fact:
        raise HTTPException(status_code=400, detail="fact is required")
    subject = (body.subject or "").strip() or fact.split(" ", 1)[0][:128]
    async with session_scope() as session:
        row = GuildFact(guild_id=gctx.guild_id, subject=subject[:128], fact=fact)
        session.add(row)
        await record_audit(
            session, actor=gctx.admin.discord_user_id, action="add_guild_fact",
            target_type="guild_fact", target_id=gctx.guild_id,
            after={"subject": subject, "fact": fact},
        )
    return {"ok": True}


@router.delete("/facts/{fact_id}")
async def delete_fact(fact_id: int, gctx: GuildContext = Depends(require_guild_admin)):
    async with session_scope() as session:
        row = await session.get(GuildFact, fact_id)
        if row is None or row.guild_id != gctx.guild_id:
            raise HTTPException(status_code=404, detail="fact not found")
        await session.delete(row)
        await record_audit(
            session, actor=gctx.admin.discord_user_id, action="delete_guild_fact",
            target_type="guild_fact", target_id=fact_id,
        )
    return {"ok": True}


@router.post("/facts/mine")
async def mine_facts(gctx: GuildContext = Depends(require_guild_admin)) -> dict:
    """Mine new glossary facts from recent conversational memory on demand — the same
    extraction the background worker runs, but triggered now and threshold-free."""
    from olisar.memory.maintenance import mine_glossary_now

    result = await mine_glossary_now(gctx.guild_id)
    dm = await mine_glossary_now(0)  # DMs are mined into the guild-0 glossary as well
    for k in ("added", "mined", "remaining"):
        result[k] = result.get(k, 0) + dm.get(k, 0)
    async with session_scope() as session:
        await record_audit(
            session, actor=gctx.admin.discord_user_id, action="mine_glossary",
            target_type="guild", target_id=gctx.guild_id, after=result,
        )
    return result


@router.post("/facts/mine-index")
async def deep_mine_facts(gctx: GuildContext = Depends(require_guild_admin)) -> dict:
    """Deep-mine glossary facts from the full message search index (every channel) — a
    broader sweep than conversational memory alone, useful for a one-off backfill."""
    from olisar.memory.maintenance import deep_mine_glossary_now

    result = await deep_mine_glossary_now(gctx.guild_id)
    dm = await deep_mine_glossary_now(0)  # DMs are deep-mined from the DM index too
    for k in ("added", "sampled"):
        result[k] = result.get(k, 0) + dm.get(k, 0)
    async with session_scope() as session:
        await record_audit(
            session, actor=gctx.admin.discord_user_id, action="deep_mine_glossary",
            target_type="guild", target_id=gctx.guild_id, after=result,
        )
    return result


@router.get("/stats")
async def get_stats(admin: AdminUser = Depends(require_admin)):
    """Gemini usage is bot-wide (one quota), so this stays account-scoped."""
    today = quota_day()
    async with session_scope() as session:
        sums = (
            func.coalesce(func.sum(GeminiUsage.request_count), 0),
            func.coalesce(func.sum(GeminiUsage.token_count), 0),
            func.coalesce(func.sum(GeminiUsage.grounding_count), 0),
        )
        rows = (
            await session.execute(
                select(GeminiUsage.model, *sums)
                .group_by(GeminiUsage.model)
                .order_by(func.min(GeminiUsage.id))
            )
        ).all()
        today_requests, _, today_grounding = (
            await session.execute(select(*sums).where(GeminiUsage.day == today))
        ).one()
    return {
        "today": {"requests": today_requests, "grounding": today_grounding},
        "by_model": {
            model: {"requests": requests, "tokens": tokens, "grounding": grounding}
            for model, requests, tokens, grounding in rows
        },
    }
