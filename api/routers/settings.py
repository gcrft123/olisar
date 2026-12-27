"""Operator settings surfaced in the dashboard's Settings popup: live logs, remote-access
status/logs/users, update checks, and the desktop menu-bar toggle. Account-scoped
(``require_admin``) — these are app-wide, not per-guild."""

from __future__ import annotations

import logging
import time

from fastapi import APIRouter, Cookie, Depends, HTTPException, Request
from sqlalchemy import select

from api.auth.deps import (
    discord_identity,
    require_admin,
    require_admin_or_local,
    require_any_session,
    require_discord_identity,
    require_operator,
)
from api.auth.oauth import DENIED_COOKIE, denied_identity
from api.auth.sessions import COOKIE_NAME, MEMBER_COOKIE_NAME
from api.routers.marketplace import _registry_error, _registry_post
from api.schemas import DesktopSettingsIn, FeedbackIn, ToolPinIn, UpdateChannelIn
from api.trust import is_local_request
from olisar import logbuffer, runtime_config, toolpin, updates
from olisar.audit import record_audit
from olisar.config import settings
from olisar.db.engine import session_scope
from olisar.db.models import AdminUser, AppConfig, Guild, GuildChannelInfo
from olisar.failures import claim as claim_failure

log = logging.getLogger("olisar.api.settings")
router = APIRouter(prefix="/api/settings", tags=["settings"])


async def require_operator_or_local(
    request: Request,
    olisar_session: str | None = Cookie(default=None, alias=COOKIE_NAME),
) -> AdminUser | None:
    """``require_admin_or_local`` for what's install-wide: someone at the machine, or the
    operator. Manage Server on one server doesn't reach a setting every server shares."""
    if is_local_request(request):
        return None
    return await require_operator(await require_admin(request, olisar_session))


@router.get("/logs")
async def get_logs(lines: int = 500, _: AdminUser | None = Depends(require_operator_or_local)) -> dict:
    """Recent backend log lines (bot + API), newest last. Every server's activity is in them,
    so they're the operator's."""
    lines = max(1, min(lines, 4000))
    return {"lines": logbuffer.tail(lines)}


@router.get("/updates")
async def get_updates(_: AdminUser | None = Depends(require_admin_or_local)) -> dict:
    """Whether a newer Olisar release is on GitHub, on this install's update channel."""
    return await updates.check_latest()


@router.put("/updates/channel")
async def put_update_channel(
    body: UpdateChannelIn, _: AdminUser | None = Depends(require_operator_or_local)
) -> dict:
    """Follow stable or beta releases. The desktop shell reads the same file before each
    check, so the tray and the in-app installer switch with it. The operator's to change:
    it moves the whole install, and a server-hosted VM with it."""
    return {"channel": updates.set_channel(body.channel)}


@router.get("/report/{token}")
async def get_report(token: str, user_id: int = Depends(require_discord_identity)) -> dict:
    """A parked blank-reply failure, for the Feedback pane to open pre-filled.

    Reached by the **Report this** button Olisar puts on a blank reply. Claimable only by
    the Discord account the failure happened to (olisar/failures.py) — the button sits in a
    channel, so the link is readable by anyone who can see the message, and a DM prompt is
    nobody else's to read back.

    The captured logs are *not* in this response and never reach the browser. They go with
    the feedback when it's submitted, attached server-side — the same rule ``include_logs``
    already follows, for the same reason: they span every member's activity.
    """
    async with session_scope() as session:
        row = await claim_failure(session, token, user_id=user_id)
        if row is None:
            # One status for "no such token", "expired" and "not yours". Distinguishing
            # them would tell a stranger which tokens are real.
            raise HTTPException(status_code=404, detail="that report link isn't valid any more")
        guild = await session.get(Guild, row.guild_id) if row.guild_id else None
        channel = await session.get(GuildChannelInfo, row.channel_id) if row.channel_id else None
        return {
            "prompt": row.prompt,
            "trigger": row.trigger,
            "when": row.created_at.isoformat() if row.created_at else None,
            # Empty server name means a DM (guild 0) — the client says so rather than
            # naming a channel the reporter would have to recognize.
            "server": guild.name if guild else "",
            "channel": channel.name if channel else "",
            "has_logs": bool(row.logs),
        }


# Feedback from someone the console turned away: at most this many an hour per account.
_DENIED_PER_HOUR = 5
_denied_sent: dict[str, list[float]] = {}


async def feedback_sender(
    request: Request,
    olisar_session: str | None = Cookie(default=None, alias=COOKIE_NAME),
    olisar_member: str | None = Cookie(default=None, alias=MEMBER_COOKIE_NAME),
    olisar_denied: str | None = Cookie(default=None, alias=DENIED_COOKIE),
) -> str:
    """Anyone ``require_any_session`` admits, plus a Discord account the console just refused.

    The access-denied screen's only way out is telling the Olisar team you're stuck, and it
    used to fail with 401: a refused sign-in creates no session. The refusal now leaves a
    signed cookie naming the account (api/auth/oauth.py), and this is the one place that
    reads it."""
    try:
        return await require_any_session(request, olisar_session, olisar_member)
    except HTTPException:
        user_id = await denied_identity(olisar_denied)
        if user_id is None:
            raise
        return f"denied:{user_id}"


def _limit_denied(actor: str) -> None:
    now = time.monotonic()
    recent = [t for t in _denied_sent.get(actor, []) if now - t < 3600]
    if len(recent) >= _DENIED_PER_HOUR:
        raise HTTPException(status_code=429, detail="Too many messages for now. Try again in an hour.")
    recent.append(now)
    _denied_sent[actor] = recent


@router.post("/feedback")
async def send_feedback(
    body: FeedbackIn,
    actor: str = Depends(feedback_sender),
    user_id: int | None = Depends(discord_identity),
) -> dict:
    """Email feedback (feedback / bug report / question) to the platform owner via the
    registry's Resend integration. Optional bot logs + attachments ride along.

    Logs are gathered **here**, not posted by the client. Reading them takes admin, so a
    member ticking "add bot logs" could only ever fail — and handing a member the bot's
    logs so they can attach them would leak every other member's activity to file one bug.
    The report still carries them; the reporter just never sees them.

    ``report_token`` changes *which* logs. A report filed from a blank reply attaches the
    ones captured at the failure, not the buffer as it stands now — by the time someone
    reaches the console the lines that explain it may be hundreds of messages back, and a
    bug report carrying the wrong hour of logs is worse than one carrying none. The toggle
    still decides whether any are attached; the token only decides which.

    ``logs`` from the client is still passed through when ``include_logs`` is off. The
    desktop app's server panel sends the VM's logs that way, as its Logs pane showed them:
    they come from the VM over SSH, and this backend's own buffer is the control panel's.
    """
    # Someone the console turned away gets a message through and nothing else: never this
    # install's logs, which span every member's activity. They can't manage this bot, so
    # nothing in them is theirs to send.
    turned_away = actor.startswith("denied:")
    if turned_away:
        _limit_denied(actor)
    logs = "" if turned_away else body.logs
    if body.include_logs and not turned_away:
        captured = ""
        if body.report_token and user_id is not None:
            # Same ownership rule as the GET: a token from someone else's button attaches
            # nothing, and the feedback still sends.
            async with session_scope() as session:
                row = await claim_failure(session, body.report_token, user_id=user_id)
                captured = row.logs if row is not None else ""
            if not captured:
                log.info(
                    "feedback cited report %s… but it wasn't claimable; attaching live logs",
                    body.report_token[:8],
                )
        logs = captured or "\n".join(logbuffer.tail(800))
    payload = {
        "category": body.category,
        "message": body.message,
        "email": body.email,
        "logs": logs,
        # Who filed it, so a member report is distinguishable from an operator's without
        # the reporter having to say so.
        "reporter": actor,
        "attachments": [a.model_dump() for a in body.attachments],
    }
    r = await _registry_post("/v1/feedback", payload)
    if r.status_code != 200:
        raise _registry_error(r, "couldn't send feedback")
    return r.json()


@router.get("/remote")
async def get_remote(request: Request, _: AdminUser = Depends(require_admin)) -> dict:
    """Remote-access (Tailscale Funnel) status, recent funnel/tunnel logs, and the list
    of admins who can reach the console."""
    from olisar.runtime.tunnel import funnel_helper_path

    mgr = getattr(request.app.state, "tunnel", None)
    status = {
        "available": mgr is not None,
        "running": bool(mgr and mgr.running),
        "starting": bool(mgr and mgr.starting),
        "helper": bool(funnel_helper_path()),
        # In a headless server deployment the funnel is env-managed (always on); the
        # console uses this to hide the on/off toggle it can't drive here.
        "headless": settings.headless,
        "hostname": await runtime_config.tunnel_hostname(),
        "public_url": await runtime_config.public_base_url(),
        # Whether this admin is at the operator's machine, where /api/tunnel can be driven
        # (renaming the device, the on/off toggle). An admin signed in over the funnel isn't.
        "local": is_local_request(request),
        # Same as /api/tunnel/status: whether turning it on can reuse a stored auth key, and
        # the device name it last used. The pane asks for a key when there's none.
        "has_key": bool(await runtime_config.tunnel_token()),
        "node": await runtime_config.tunnel_node(),
    }
    # Tunnel-related lines from the in-memory log (the funnel helper + our manager).
    logs = logbuffer.tail(300, contains="olisar.tunnel") + logbuffer.tail(300, contains="olisar.api.tunnel")
    logs = sorted(set(logs))[-200:]

    async with session_scope() as session:
        rows = (await session.execute(select(AdminUser).order_by(AdminUser.last_login.desc()))).scalars().all()
        users = [
            {
                "username": u.username or str(u.discord_user_id),
                "granted_via": (u.granted_via.value if hasattr(u.granted_via, "value") else str(u.granted_via)),
                "is_allowlisted": bool(u.is_allowlisted),
                "last_login": u.last_login.isoformat() if u.last_login else None,
                "guild_count": len(u.managed_guild_ids or []),
            }
            for u in rows
        ]
    return {"status": status, "logs": logs, "users": users}


@router.get("/pin")
async def get_pin(_: AdminUser = Depends(require_admin)) -> dict:
    """Whether a tool PIN is set, and how long a prompt waits.

    The PIN itself is never returned — it is stored as a hash and there is no read path
    for it, here or anywhere else. What it guards is chosen per server (``pin_actions`` on
    /api/config); ``gated_tools`` is only the ``OLISAR_PIN_GATED_TOOLS`` override, which is
    empty in every shipped configuration.
    """
    async with session_scope() as session:
        state = await toolpin.get_state(session)
    return {
        "is_set": state.is_set,
        "timeout_sec": state.timeout_sec,
        "updated_at": state.updated_at.isoformat() if state.updated_at else None,
        "gated_tools": sorted(toolpin.gated_tools()),
    }


@router.put("/pin")
async def put_pin(body: ToolPinIn, admin: AdminUser = Depends(require_operator)) -> dict:
    """Set or change the PIN, the wait, or both.

    The operator's alone: there is one PIN for the whole install, so Manage Server on one
    server mustn't be able to change or remove what confirms actions on every other.

    Changing it doesn't ask for the current one. The operator can already rewrite the
    persona, read the audit log and wipe the bot's memory, so a current-PIN challenge here
    would buy nothing and would lock out an operator who forgot four digits — with no
    recovery path that isn't "edit the database".
    """
    if body.pin is None and body.timeout_sec is None:
        raise HTTPException(status_code=400, detail="nothing to change")
    async with session_scope() as session:
        after: dict = {}
        if body.timeout_sec is not None:
            after["timeout_sec"] = await toolpin.set_timeout(session, body.timeout_sec)
        if body.pin is not None:
            try:
                await toolpin.set_pin(session, body.pin, actor=admin.discord_user_id)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            after["pin"] = "set"  # never the digits, not even hashed
        await record_audit(
            session, actor=admin.discord_user_id, action="update_tool_pin",
            target_type="tool_pin", target_id=1, after=after,
        )
    return {"ok": True}


@router.delete("/pin")
async def delete_pin(admin: AdminUser = Depends(require_operator)) -> dict:
    """Remove the PIN. Anything gated then has no way to be confirmed, so it won't run."""
    async with session_scope() as session:
        await toolpin.clear_pin(session)
        await record_audit(
            session, actor=admin.discord_user_id, action="clear_tool_pin",
            target_type="tool_pin", target_id=1, after={"pin": "cleared"},
        )
    return {"ok": True}


@router.get("/desktop")
async def get_desktop(_: AdminUser | None = Depends(require_admin_or_local)) -> dict:
    """The desktop menu-bar toggle (honored by the Electron shell)."""
    async with session_scope() as session:
        cfg = await session.get(AppConfig, 1)
        return {"show_in_menu_bar": bool(cfg.show_in_menu_bar) if cfg else True}


@router.put("/desktop")
async def put_desktop(body: DesktopSettingsIn, _: AdminUser | None = Depends(require_admin_or_local)) -> dict:
    async with session_scope() as session:
        cfg = await session.get(AppConfig, 1)
        if cfg is None:
            cfg = AppConfig(id=1)
            session.add(cfg)
        if body.show_in_menu_bar is not None:
            cfg.show_in_menu_bar = body.show_in_menu_bar
    return {"ok": True}
