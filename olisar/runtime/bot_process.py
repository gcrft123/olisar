"""Starting one bot's process (``--worker <id>``), and the gateway's first one early.

Stdlib-only on purpose. The gateway spends most of its own start loading FastAPI, and the bot
the console opens on takes longer than that to come up, so ``head_start`` runs before any of it
is imported and the two load side by side."""

from __future__ import annotations

import os
import secrets
import subprocess
import sys
from dataclasses import dataclass

from olisar.runtime import profiles
from olisar.runtime.local_token import LOCAL_TOKEN_ENV, local_token, local_token_was_handed_in
from olisar.runtime.paths import home_dir
from olisar.runtime.shared_node import adopt_shared_tailscale

# The first line a worker prints: the gateway reads its private port from it.
WORKER_PORT_MARKER = "OLISAR_WORKER_PORT="

# Configuration that belongs to one bot. A developer's environment configures the original
# bot; every other bot starts without these, so it can't inherit that bot's token or keys
# through the .env fallbacks.
_BOT_SPECIFIC_ENV = (
    "DISCORD_TOKEN", "DISCORD_CLIENT_ID", "DISCORD_CLIENT_SECRET", "TARGET_GUILD_ID",
    "GEMINI_API_KEY", "CLOUDFLARE_ACCOUNT_ID", "CLOUDFLARE_API_TOKEN", "UEX_API_KEY",
    "TAILSCALE_AUTH", "OLISAR_FUNNEL_HOSTNAME", "SESSION_SECRET", "PUBLIC_BASE_URL",
)


def command(profile_id: str) -> list[str]:
    if getattr(sys, "frozen", False):  # the PyInstaller bundle is the backend binary itself
        return [sys.executable, "--worker", profile_id]
    return [sys.executable, "-m", "olisar.runtime", "--worker", profile_id]


def environment(profile_id: str, *, console_url: str, token: str) -> dict[str, str]:
    legacy = profiles.is_legacy(profile_id)
    env = dict(os.environ)
    if not legacy:
        for key in _BOT_SPECIFIC_ENV:
            env.pop(key, None)
        env["OLISAR_NO_DOTENV"] = "1"
    env.update({
        "OLISAR_HOME": str(home_dir()),
        "OLISAR_DATA_DIR": str(profiles.data_dir_for(profile_id)),
        "DATABASE_PATH": str(profiles.db_path_for(profile_id)),
        "OLISAR_PROFILE_ID": profile_id,
        "OLISAR_CONSOLE_URL": console_url,
        "OLISAR_GATEWAY_TOKEN": token,
        LOCAL_TOKEN_ENV: local_token(),
        "OLISAR_COOKIE_SUFFIX": "" if legacy else f"_{profile_id}",
        "PYTHONUNBUFFERED": "1",
        "PYTHONUTF8": "1",
        "PYTHONIOENCODING": "utf-8",
    })
    env.pop("OLISAR_PORT", None)  # a worker picks its own port
    return env


def spawn(argv: list[str], env: dict[str, str]) -> subprocess.Popen:
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
    return subprocess.Popen(
        argv,
        env=env,
        stdin=subprocess.PIPE,  # held open for our lifetime; EOF tells the worker we're gone
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
        creationflags=creationflags,
    )


@dataclass
class HeadStart:
    """What the gateway had already settled, and started, before it loaded."""

    console_url: str
    token: str
    profile_id: str
    proc: subprocess.Popen | None


def head_start(port: int) -> HeadStart:
    """Settle which bot the console opens on, and start it."""
    last_active = profiles.active_id()  # the bot on screen when the app last ran
    profiles.set_active(profiles.default_id())  # the console opens on the launch default
    # A deletion that stopped partway goes first: the original bot's Tailscale node, say,
    # mustn't be handed to another bot, and nothing of a deleted bot should start again.
    profiles.finish_deletions()
    adopt_shared_tailscale(last_active)

    first = HeadStart(f"http://127.0.0.1:{port}", secrets.token_urlsafe(32), profiles.active_id(), None)
    # With no shell to hand it a token, the gateway announces its own first (see api.trust),
    # and a bot started here would have been given one nobody was told about.
    if local_token_was_handed_in():
        try:
            first.proc = spawn(
                command(first.profile_id),
                environment(first.profile_id, console_url=first.console_url, token=first.token),
            )
        except OSError:
            pass  # the gateway tries again, and reports what's wrong
    return first
