"""Unified backend: run the FastAPI app (serving the built dashboard) and one Discord bot on
a single asyncio event loop. ``olisar/runtime/__main__.py`` is the CLI entry.

One process is one bot. It runs two ways, which differ only in which database they pin, what
origin the console is reached at, and how they learn to stop:

  - single (``run``) — the whole install is one bot: the Docker image on a VM, a source run.
  - worker (``run_worker``) — one bot of a desktop install. The gateway
    (:mod:`olisar.runtime.gateway`) starts one per bot on a private port, with that bot's own
    data dir, and routes the console to whichever the operator is looking at.

The bot runs as a restartable background task owned by ``BotSupervisor`` rather than on the
foreground, so a bot crash never takes the API/dashboard down, and the first-run setup wizard
stays reachable before any token exists.
"""

from __future__ import annotations

import asyncio
import contextlib
import gc
import logging
import signal
import socket

import uvicorn

from olisar.runtime.bot_process import WORKER_PORT_MARKER

log = logging.getLogger("olisar.runtime")

# How long a worker whose gateway has gone gets to shut down before it just exits.
SHUTDOWN_DEADLINE = 20.0
# How long after it starts serving a bot runs the self-checks that nothing waits on.
SELF_CHECKS_AFTER = 5.0
# How long to wait before trying again to bring remote access up; the last one repeats.
TUNNEL_RETRY_AFTER = (30.0, 60.0, 120.0, 300.0)


def _exit_now() -> None:
    """Leave without the usual cleanup, but not without stopping the Tailscale helper, which
    would otherwise keep this bot's node and public address for a port nobody serves."""
    import os

    from olisar.runtime.tunnel import kill_helpers

    with contextlib.suppress(Exception):
        kill_helpers()
    os._exit(0)


async def _describe_failure(exc: Exception, token: str) -> dict:
    """What the console should say about a bot that stopped with ``exc``: ``{"kind":
    "intents", "missing", "app_id"}``, ``{"kind": "token"}`` or ``{"kind": "other",
    "message"}``. Discord refuses a connection over intents without naming them, so they're
    read back from the app's settings (see ``discord_app.inspect``)."""
    import discord

    from olisar import discord_app

    if isinstance(exc, discord.PrivilegedIntentsRequired):
        try:
            app = await discord_app.inspect(token)
        except Exception:  # noqa: BLE001 (Discord unreachable: name every intent it asks for)
            return {"kind": "intents", "missing": discord_app.required_intents(), "app_id": ""}
        return {"kind": "intents", "missing": app["intents_missing"], "app_id": app["id"]}
    # 4004: the token stopped working while the bot was connected.
    if isinstance(exc, discord.LoginFailure) or (isinstance(exc, discord.ConnectionClosed) and exc.code == 4004):
        return {"kind": "token"}
    if isinstance(exc, discord.gateway.ReconnectWebSocket):  # its own text is "None"
        return {"kind": "other", "message": "Discord closed the connection before it was ready"}
    return {"kind": "other", "message": str(exc)[:300] or type(exc).__name__}


def _couldnt_reach_discord(exc: Exception) -> bool:
    """Whether signing in failed over the network or on Discord's side, which passes, rather
    than over something that would only fail again."""
    import aiohttp
    import discord

    if isinstance(exc, discord.HTTPException):
        return exc.status == 429 or exc.status >= 500
    # Discord hung up before saying hello, which discord.py means to answer by reconnecting.
    return isinstance(exc, (OSError, aiohttp.ClientError, discord.gateway.ReconnectWebSocket))


class BotSupervisor:
    """The discord.py bot as a lazily-started, restartable background task. One per process:
    ``profile_id`` names the bot profile this process was started for."""

    def __init__(self, profile_id: str | None = None) -> None:
        self.profile_id = profile_id
        self._task: asyncio.Task | None = None
        self._bot = None
        self._error: dict | None = None

    @property
    def running(self) -> bool:
        return self._task is not None and not self._task.done()

    @property
    def error(self) -> dict | None:
        """Why the bot last stopped on its own, until a later attempt gets through (see
        ``_describe_failure``), with ``"retrying": True`` while it's still being tried. A crash
        used to be a log line and nothing else: every status surface then called the bot
        "offline", the same as one the operator switched off."""
        if self._error is not None and self._bot is not None and self._bot.is_ready():
            self._error = None
        return self._error

    @property
    def bot(self):
        """The live discord.py client, or None when the bot isn't running. Used by the
        API to re-check an admin's Manage-Server permission against the guild in real time."""
        return self._bot

    async def start(self) -> None:
        """Start the bot if a token is configured; otherwise idle (awaiting setup)."""
        if self.running:
            return
        await _apply_runtime_config()  # fold DB config into settings before cogs load
        from olisar import runtime_config

        # Server-hosted profiles run the bot on the operator's cloud VM — this local install
        # is only their control panel, so never launch a local bot for them.
        if await runtime_config.hosting_mode() == "server":
            log.info("profile %s is server-hosted — no local bot", self.profile_id)
            return
        token = await _resolve_token()
        if not token:
            log.warning("no Discord token configured — bot idle, awaiting setup")
            return
        self._task = asyncio.create_task(self._run(token), name="olisar-bot")
        log.info("bot task started")
        await publish_bot_running(True)

    # How long to wait before signing in again when Discord couldn't be reached; the last repeats.
    retry_after = (5.0, 10.0, 20.0, 40.0, 60.0)

    async def _run(self, token: str) -> None:
        """Run the bot, signing in again for as long as Discord can't be reached. discord.py
        reconnects by itself once it's in, but its first request to Discord gets one try, and a
        machine that has just booted may not have a network yet."""
        from olisar import runtime_config

        await asyncio.to_thread(_load_bot_libraries)
        waits = iter(self.retry_after)
        try:
            while await self._attempt(token):
                wait = next(waits, self.retry_after[-1])
                log.warning("couldn't reach Discord (%s); trying again in %.0fs", self._error.get("message"), wait)
                await asyncio.sleep(wait)
                if await runtime_config.hosting_mode() == "server":
                    return  # deployed to a server meanwhile, where it runs now
        except Exception as exc:
            log.exception("bot task crashed")
            self._error = await _describe_failure(exc, token)
        finally:
            if self._error is not None and self._error.get("retrying"):
                self._error = None

    async def _attempt(self, token: str) -> bool:
        """Run the bot until it stops. True when it never got in and is worth another try."""
        import discord

        from bot.client import OlisarBot

        bot = self._bot = OlisarBot()
        watch = asyncio.create_task(self._watch_connect(bot, token), name="olisar-bot-watch")
        try:
            async with bot:
                try:
                    await bot.start(token)
                except Exception as exc:
                    # Closed by stop() or the watchdog, which leaves discord.py raising whatever
                    # it was in the middle of. It closes itself only over a ConnectionClosed.
                    if self._bot is not bot or (
                        bot.is_closed() and not isinstance(exc, discord.ConnectionClosed)
                    ):
                        return False
                    # When the first connection to the gateway fails, discord.py's handling of it
                    # trips over the socket it doesn't have yet. What failed is underneath.
                    if isinstance(exc, AttributeError) and bot.ws is None and exc.__context__:
                        exc = exc.__context__
                    if not _couldnt_reach_discord(exc):
                        raise
                    self._error = {**await _describe_failure(exc, token), "retrying": True}
                    return True
            return False
        finally:
            watch.cancel()
            if self._bot is bot:
                self._bot = None

    # How long a bot gets to become ready before the watchdog asks Discord why it hasn't.
    connect_grace = 20.0
    # How long to wait before asking again when Discord couldn't answer; the last one repeats.
    ask_again_after = (5.0, 10.0, 20.0, 40.0, 60.0)

    async def _watch_connect(self, bot, token: str) -> None:
        """Stop a bot Discord won't let in over an intent, and say why.

        discord.py raises on the 4014 close Discord's docs describe for a disallowed
        intent, but Discord answers with an invalid session instead (seen 2026-09-24), and
        discord.py takes that as a cue to identify again. The bot then retries every few
        seconds forever: never ready, never failing, and spending the token's daily budget of
        1000 identifies, past which Discord resets the token. So if it isn't ready in time,
        the app's intents are read back, and a bot missing one is stopped rather than left
        to loop. Reading them back can fail too (a 429, a 5xx, a dropped connection), and
        giving up then would leave the loop running, so it's asked again, less often each
        time, for as long as the bot is neither in nor stopped."""
        from olisar import discord_app

        await asyncio.sleep(self.connect_grace)
        waits = iter(self.ask_again_after)
        while True:
            if bot.is_ready() or bot.is_closed():
                return
            try:
                app = await discord_app.inspect(token)
                break
            except Exception as exc:  # noqa: BLE001 (can't tell why yet; ask again)
                wait = next(waits, self.ask_again_after[-1])
                log.warning("bot not ready and Discord couldn't say why (%s); asking again in %.0fs",
                            type(exc).__name__, wait)
                await asyncio.sleep(wait)
        if not app["intents_missing"]:
            return  # a slow start, not a refusal
        log.warning("bot not ready after %.0fs and its app is missing intents %s; stopping it",
                    self.connect_grace, ", ".join(app["intents_missing"]))
        self._error = {"kind": "intents", "missing": app["intents_missing"], "app_id": app["id"]}
        await bot.close()

    async def stop(self) -> None:
        task, bot = self._task, self._bot
        self._task, self._bot = None, None
        if bot is not None:
            with contextlib.suppress(Exception):
                await bot.close()
        if task is not None:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task
            log.info("bot task stopped")

    async def restart(self) -> None:
        """Stop and re-start the bot — used when the token/target guild changes."""
        await self.stop()
        await self.start()


def _load_bot_libraries() -> None:
    """Import what a bot needs and the console doesn't (see ``olisar.lazy``), so the first
    reply doesn't wait on it. On a thread, because it's most of a second's work and the console
    is already being served by then. Only other people's packages: they never import ours, so
    this can't meet the event loop halfway through one of our own import cycles."""
    import discord.ext.commands  # noqa: F401
    import google.genai  # noqa: F401
    import google.genai.errors  # noqa: F401
    import google.genai.types  # noqa: F401
    import PIL.Image  # noqa: F401


async def _resolve_token() -> str:
    from olisar import runtime_config

    return await runtime_config.discord_token()


_ENV_TARGET_GUILD_ID: int | None = None


def _env_target_guild_id() -> int:
    """The ``.env``-provided home guild, snapshotted once before any per-profile mutation, so
    ``_apply_runtime_config`` can fall back to it when a profile's DB sets none."""
    global _ENV_TARGET_GUILD_ID
    if _ENV_TARGET_GUILD_ID is None:
        from olisar.config import settings

        _ENV_TARGET_GUILD_ID = int(getattr(settings, "target_guild_id", 0) or 0)
    return _ENV_TARGET_GUILD_ID


async def _apply_runtime_config() -> None:
    """Fold DB-backed runtime config into the in-memory ``settings`` singleton so the
    many synchronous ``settings.target_guild_id`` read sites (slash-command
    registration, DM handling) see the configured guild. Resolve-once: changing the
    target guild takes effect on the next bot (re)start.

    Assigns the home guild **unconditionally** (including 0), reading it straight from this
    profile's DB rather than the fallback accessor, so a DB that clears it clears it here."""
    from olisar import runtime_config
    from olisar.config import settings

    env_fallback = _env_target_guild_id()  # captured before we mutate settings below
    db_gid = await runtime_config.db_target_guild_id()
    settings.target_guild_id = db_gid or env_fallback


def bot_supervisor(app) -> BotSupervisor | None:
    """This process's ``BotSupervisor`` (None in the standalone dev API)."""
    return getattr(app.state, "bot_supervisor", None)


async def publish_bot_running(running: bool) -> None:
    """Tell the desktop server panel whether this process's Discord bot is up.

    The panel reads ``state.json`` over SSH. A server-mode process is that panel, not the
    bot, so it doesn't publish — a false here would be this machine's file. ``False`` is a
    real value and survives later rewrites until the bot is started again.
    """
    from olisar import runtime_config
    from olisar.runtime import state

    if await runtime_config.hosting_mode() == "server":
        return
    state.write(bot_running=running)


async def start_bot(app) -> None:
    supervisor = bot_supervisor(app)
    if supervisor is not None:
        await supervisor.start()


async def stop_bot(app) -> None:
    supervisor = bot_supervisor(app)
    if supervisor is not None:
        with contextlib.suppress(Exception):
            await supervisor.stop()


async def stop_tunnel(app) -> None:
    tunnel = getattr(app.state, "tunnel", None) if app is not None else None
    if tunnel is not None:
        await tunnel.stop()


def start_tunnel(app) -> None:
    """Bring remote access up, if it's on, without waiting for it. ``tunnel_start`` is the
    first try, and ``tunnel_retry`` the ones after it, if that fails."""
    tunnel = getattr(app.state, "tunnel", None) if app is not None else None
    if tunnel is not None:
        first = asyncio.create_task(_auto_start_tunnel(tunnel), name="olisar-tunnel-start")
        app.state.tunnel_start = first
        app.state.tunnel_retry = asyncio.create_task(_retry_tunnel(tunnel, first), name="olisar-tunnel-retry")


async def _retry_tunnel(tunnel, first: asyncio.Task) -> None:
    """Keep trying to bring the Funnel up after ``first`` couldn't, until it's up or something
    stops it: the console, or a move, which copies the device and can't have it running."""
    stops = tunnel.stops
    waits = iter(TUNNEL_RETRY_AFTER)
    again = await first
    while again:
        await asyncio.sleep(next(waits, TUNNEL_RETRY_AFTER[-1]))
        if tunnel.running or tunnel.stops != stops:
            return
        again = await _auto_start_tunnel(tunnel)


async def init_database() -> None:
    """Create/upgrade the schema and seed guild defaults — idempotent, replaces the
    old manual ``python -m scripts.init_db`` step so a fresh install just works.

    ``create_schema`` migrates forward only (and drops a table whose primary key changed),
    so snapshot the database first whenever a *different* build is about to touch it."""
    from scripts.init_db import (
        create_schema,
        migrate_model_default,
        migrate_to_auto,
        seed_builtins,
        seed_defaults,
    )

    from olisar.config import settings
    from olisar.runtime import dbbackup
    from olisar.updates import current_version

    version = current_version()
    dbbackup.before_migration(settings.database_path, version)
    await create_schema()
    moved = await migrate_model_default()
    if moved:
        from olisar.gemini.models import DEFAULT_CHAT_MODEL

        log.info(
            "moved %d guild(s) off the auto-updating model alias onto %s",
            moved, DEFAULT_CHAT_MODEL,
        )
    automatic = await migrate_to_auto()
    if automatic:
        log.info("moved %d guild(s) from the seeded default model to Automatic", automatic)
    dbbackup.record_version(settings.database_path, version)
    await seed_defaults()
    await seed_builtins()

    from olisar.gemini.rate_limiter import restore_spent

    try:
        spent = await restore_spent()
    except Exception:
        # Costs one refused request per spent model, which then parks it again.
        log.exception("couldn't restore which models are out of requests today")
    else:
        if spent:
            log.info("%d model(s) already out of requests for today; parked until the reset", spent)

    from olisar.gemini import spend, tier

    try:
        await tier.restore()
    except Exception:
        # The first request asks Google again.
        log.exception("couldn't restore whether the Gemini key has billing on")
    try:
        await spend.restore()
    except Exception:
        # The budget would count this month from zero: say so rather than spend past it.
        log.exception("couldn't restore this month's Gemini spend; the budget counts from now")


async def _self_check() -> bool:
    """Confirm sqlite-vec + FTS5 loaded (the #1 packaging risk). Returns True on
    success; the result is surfaced on ``/api/health`` (``vec``) so the tray can warn
    when a packaged bundle is missing the native extension."""
    from sqlalchemy import text

    from olisar.db.engine import session_scope

    try:
        async with session_scope() as session:
            ver = await session.scalar(text("SELECT vec_version()"))
            # FTS5 smoke test: build a throwaway virtual table (rolled back).
            await session.execute(text("CREATE VIRTUAL TABLE temp._vec_check USING fts5(x)"))
            await session.execute(text("DROP TABLE temp._vec_check"))
        log.info("sqlite-vec + FTS5 loaded (vec_version=%s)", ver)
        return True
    except Exception:
        log.exception("sqlite-vec/FTS5 self-check FAILED — vector search will not work")
        return False


async def _check_extension_tools(app, server) -> None:
    """The self-checks nothing waits on: the extension sandbox (the #2 packaging risk), the
    vendored TypeScript compiler extensions are authored with, and bundle signing. Loading the
    9 MB compiler alone takes about as much work as the rest of a start, so they wait until this
    bot, and the others starting beside it, are up. A server has no others, and runs them as soon
    as it answers: ``olisar-update.sh`` only trusts a release that's still up after loading the
    compiler. ``/api/health`` reports each as null until it has run."""
    from olisar.config import settings

    while not server.started:
        await asyncio.sleep(0.05)
    if not settings.headless:
        await asyncio.sleep(SELF_CHECKS_AFTER)
    from olisar import sandbox
    from olisar.extensions import signing
    from olisar.runtime import state
    from olisar.sandbox import transpile

    checks = (
        ("transpile_ok", transpile.self_check,
         "transpile self-check FAILED — authoring/importing extensions won't work"),
        ("sandbox_ok", sandbox.self_check,
         "extension sandbox self-check FAILED — SDK extensions (incl. built-ins) won't run"),
        ("signing_ok", signing.self_check,
         "signing self-check FAILED — .olx bundles won't be signed/verified"),
    )
    results = {}
    for name, check, failed in checks:
        results[name] = await asyncio.to_thread(check)
        setattr(app.state, name, results[name])
        if not results[name]:
            log.error(failed)
    state.write(**results)


async def run(
    host: str, port: int, *, sock: socket.socket | None = None, stop: asyncio.Event | None = None,
) -> None:
    """Single-bot mode: serve the install's launch-default bot until SIGINT/SIGTERM, or ``stop``.
    ``sock`` is a socket already bound to ``port``."""
    from api import trust
    from olisar.runtime import profiles
    from olisar.runtime.paths import home_dir

    # Adopt the launch default as active, then pin the DB to it. Runs after bootstrap_env()
    # (which set the default DATABASE_PATH), so the profile's own path wins.
    profiles.set_active(profiles.default_id())
    profile_id = profiles.active_id()
    trust.announce_local_token(home_dir(), f"http://127.0.0.1:{port}")
    await serve_instance(
        profile_id=profile_id,
        db_path=str(profiles.db_path_for(profile_id)),
        host=host,
        port=port,
        sock=sock,
        stop=stop,
    )


async def run_worker(profile_id: str) -> None:
    """Worker mode: serve one bot of a desktop install on a private loopback port.

    Binds before anything else and prints the port, so the gateway knows where to look while
    the database is still being prepared. The gateway holds our stdin open for as long as it
    lives: EOF means it's gone (quit, crashed, or killed outright — on Windows that's the only
    kind of kill there is), so shut down, and don't linger past a deadline doing it. An
    orphaned worker would keep this bot logged in to Discord next to its replacement."""
    import os
    import sys
    import threading

    from olisar.runtime import paths

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    # Listening before there's anything to answer: the gateway's health check then waits in the
    # queue and is answered the moment we can, where a refused one would have to be retried.
    sock.listen(128)
    print(f"{WORKER_PORT_MARKER}{sock.getsockname()[1]}", flush=True)

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()

    def watch_parent() -> None:
        # os.read on the descriptor, not sys.stdin: a daemon thread parked inside the buffered
        # reader holds its lock, and interpreter shutdown aborts on that lock if this process
        # exits for any other reason (a crash during boot) while we're still waiting here.
        with contextlib.suppress(Exception):
            fd = sys.stdin.fileno()
            while os.read(fd, 4096):
                pass
        loop.call_soon_threadsafe(stop.set)
        threading.Timer(SHUTDOWN_DEADLINE, _exit_now).start()

    threading.Thread(target=watch_parent, name="olisar-parent-watch", daemon=True).start()

    await serve_instance(
        profile_id=profile_id,
        db_path=str(paths.db_path()),
        console_url=os.environ.get("OLISAR_CONSOLE_URL") or None,
        sock=sock,
        stop=stop,
    )


async def _auto_start_tunnel(tunnel) -> bool:
    """Bring the Funnel up when the operator enabled it, or in a headless server deployment
    given a Tailscale auth key, so a cloud VM publishes its …ts.net URL without the
    loopback-only /api/tunnel/enable call. Then publish how that went. Returns whether it
    failed in a way that's worth another try.

    Runs beside the bot and the console rather than ahead of them: with Tailscale unreachable
    it takes up to 100 seconds to give up, and neither of them needs it."""
    from olisar import runtime_config
    from olisar.config import settings
    from olisar.runtime import state
    from olisar.runtime.paths import tailscale_state_dir
    from olisar.runtime.tunnel import STOPPED, may_pass

    stops = tunnel.stops
    try:
        # On a server the key and the device name live in the VM's .env, which is where the
        # control panel replaces a dead key or renames the device. A copy in the database (a
        # local→server move carries the local one over) would otherwise shadow them, and the
        # new value would never be tried.
        token = (settings.tunnel_token if settings.headless else "") or await runtime_config.tunnel_token()
        node = (settings.tunnel_node if settings.headless else "") or await runtime_config.tunnel_node()
        if not (await runtime_config.tunnel_enabled() or (settings.headless and token)):
            return False
        if tunnel.stops != stops:
            return False
        ok, result = await tunnel.start(
            token, node or "olisar", runtime_config.listen_url(), str(tailscale_state_dir())
        )
        if result == STOPPED:
            return False  # the console turned it off meanwhile, and recorded that itself
        if not ok:
            # The URL already published is then the loopback one, or a stale …ts.net host from
            # a boot where the Funnel did come up, and neither reaches the console.
            log.warning("Funnel auto-start skipped: %s", result)
            state.write(tunnel_error=result)
            return may_pass(result)
        # Persist so public_base_url() / the OAuth redirect resolve to the public …ts.net host.
        # Headless, nothing else ever records that it's on. Elsewhere it already says so, unless
        # it was turned off a moment ago, which this mustn't undo.
        host = result.replace("https://", "").replace("http://", "").rstrip("/")
        await runtime_config.save(
            tunnel_hostname=host, **({"tunnel_enabled": True} if settings.headless else {})
        )
        if tunnel.running:
            state.write(public_url=await runtime_config.public_base_url(), tunnel_error="")
        return False
    except Exception as exc:  # the bot and the console carry on without it
        log.exception("couldn't bring up the Funnel")
        state.write(tunnel_error=str(exc) or type(exc).__name__)
        return False


async def serve_instance(
    *,
    profile_id: str,
    db_path: str,
    console_url: str | None = None,
    host: str = "127.0.0.1",
    port: int = 0,
    sock: socket.socket | None = None,
    stop: asyncio.Event | None = None,
) -> None:
    """Boot the DB, then serve the API + this bot on one loop until told to stop.

    ``console_url`` is the origin the operator's console is reached at, when that isn't this
    server itself (a worker behind the gateway) — the local OAuth redirect is built from it.
    ``sock`` is an already-bound listening socket to serve on instead of ``host``/``port``."""
    from api.main import create_app
    from olisar import runtime_config
    from olisar.config import settings
    from olisar.db import engine
    from olisar.gemini.client import get_gemini
    from olisar.runtime.http_server import Server

    listen_port = sock.getsockname()[1] if sock is not None else port
    # The browser/Discord reach us over loopback regardless of the bind host, so the
    # public URL (and thus the OAuth redirect) uses 127.0.0.1 + the chosen port.
    runtime_config.set_local_base_url(console_url or f"http://127.0.0.1:{listen_port}")
    runtime_config.set_listen_url(f"http://127.0.0.1:{listen_port}")

    engine.pin_database(db_path)
    settings.database_path = db_path  # for the few places that read it directly

    await init_database()
    await _apply_runtime_config()
    vec_ok = await _self_check()

    app = create_app()
    app.state.vec_ok = vec_ok  # surfaced on /api/health for the tray
    app.state.profile_id = profile_id
    app.state.bot_supervisor = BotSupervisor(profile_id)

    # Trust X-Forwarded-* from the Tailscale Funnel sidecar (a local-only reverse proxy
    # in front of this server) so the OAuth flow sees the real public host/scheme.
    server = Server(uvicorn.Config(
        app, host=host, port=listen_port, loop="asyncio", log_config=None,
        proxy_headers=True, forwarded_allow_ips="127.0.0.1",
    ))

    async def _sign_out() -> None:
        """Close the Discord session while the server winds down, not after it."""
        await server.stopping.wait()
        await stop_bot(app)

    gc.freeze()  # everything loaded so far is here to stay (barring about 1,000 small objects)
    gc.enable()
    signing_out = asyncio.create_task(_sign_out(), name="olisar-sign-out")

    from olisar.runtime.paths import tailscale_state_dir
    from olisar.runtime.tunnel import FunnelManager, reap_stale_helper

    tunnel = FunnelManager()
    app.state.tunnel = tunnel  # /api/tunnel control + tray toggle
    background: list[asyncio.Task] = []
    # From here on, whatever stops us stops the Tailscale helper too: a failure on the way up
    # included, which would otherwise leave it holding this bot's node.
    try:
        # A helper an earlier run of this bot left behind keeps its node even with remote
        # access now off, and nothing else would ever stop it.
        await asyncio.to_thread(reap_stale_helper, str(tailscale_state_dir()))
        # Publish what only this process knows (public URL + self-check result) so an
        # out-of-band reader doesn't have to grep our logs for it. In a server deployment
        # that reader is the desktop control panel, over `docker exec … cat`.
        from olisar.runtime import state

        state.write(
            public_url=await runtime_config.public_base_url(),
            vec_ok=vec_ok,
        )
        start_tunnel(app)
        tunnel_up = app.state.tunnel_start
        background += [tunnel_up, app.state.tunnel_retry]

        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            with contextlib.suppress(NotImplementedError):  # SIGTERM is absent on Windows
                loop.add_signal_handler(sig, server.stop)

        if stop is not None:
            async def _stop_when_told() -> None:
                await stop.wait()
                server.stop()

            background.append(asyncio.create_task(_stop_when_told(), name="olisar-stop-watch"))

        await start_bot(app)

        # Server hosting: this install is the control panel for a bot running on the operator's
        # VM. If we've come up ahead of that VM — which is what every launch after the app
        # updated itself looks like — bring the VM onto the newest release too. This replaced
        # the daily systemd timer the VM used to run: the client is the side that knows a
        # release exists, so it's the side that applies it.
        if await runtime_config.hosting_mode() == "server":
            from olisar.runtime import remote

            remote.spawn_autoupdate()

        # A server's first healthy check tells the control panel that state.json holds this
        # boot's Funnel outcome (see remote._settled_probe), so it isn't answered before then.
        # Nobody can reach that console any other way, and the bot is already running.
        if settings.headless:
            stopping = asyncio.create_task(server.stopping.wait(), name="olisar-stop-wait")
            background.append(stopping)
            await asyncio.wait({tunnel_up, stopping}, return_when=asyncio.FIRST_COMPLETED)
        if server.should_exit:
            return

        background.append(
            asyncio.create_task(_check_extension_tools(app, server), name="olisar-self-checks")
        )
        log.info("backend listening on %s", runtime_config.listen_url())
        await server.serve(sockets=[sock] if sock is not None else None)
    finally:
        for task in background:
            task.cancel()
        await asyncio.gather(*background, return_exceptions=True)
        server.stop()
        await signing_out
        # Told to stop while the bot was still being started, that had nothing to sign out yet.
        await stop_bot(app)
        await tunnel.stop()
        with contextlib.suppress(Exception):
            await get_gemini().aclose()
        with contextlib.suppress(Exception):
            await engine.get_engine().dispose()
