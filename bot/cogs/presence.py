"""Presence / status — part of the 'living creature' feel.

On startup the bot connects with the last status it had, and Olisar invents a new
Discord custom status, in character, via the model (so it's a little different each
boot). Falls back to a curated line if the model is unavailable (no key, rate-limited).
Olisar can also change it mid-run with the ``set_status`` tool. Status + avatar are
settable at runtime; the profile *bio* is not (that stays a copy-paste affordance in the
dashboard). Either way the status is noted in ``bot_activity`` for the server app's
activity feed.
"""

from __future__ import annotations

import logging
import random

import discord
from discord.ext import commands
from google.genai import types
from sqlalchemy import select

from olisar.config import settings
from olisar.db.engine import session_scope
from olisar.db.models import BotActivity, Persona
from olisar.gemini.client import get_gemini
from olisar.memory.writer import record_bot_activity
from olisar.persona import DEFAULT_PERSONA_NAME, DEFAULT_SYSTEM_PROMPT, DEFAULT_TONE_NOTES

log = logging.getLogger("olisar.presence")

_FALLBACKS = ["hanging out ⛰️", "watching the stars", "lurking", "thinking it over", "online and around"]

_STATUS_PROMPT = (
    "Write your Discord custom status for right now — the short line that shows under your name. "
    "Make it in-character and a little different each time: at most ~6 words, lowercase-ish is fine, "
    "no surrounding quotes. Reply with ONLY the status text."
)


class Presence(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self._set = False  # once per process (on_ready re-fires on reconnect)

    async def cog_load(self) -> None:
        """Identify with the last status, so there's one up while the model thinks of the next."""
        try:
            async with session_scope() as session:
                last = await session.scalar(
                    select(BotActivity.text).where(BotActivity.kind == "status")
                    .order_by(BotActivity.id.desc()).limit(1)
                )
        except Exception:  # noqa: BLE001 — worth a blank status for a moment, not a failed start
            log.exception("couldn't read the last status")
            return
        if last:
            self.bot.activity = discord.CustomActivity(name=last[:128])

    @commands.Cog.listener()
    async def on_ready(self) -> None:
        if self._set:
            return
        self._set = True
        status = await self._invent_status()
        await self.bot.change_presence(
            status=discord.Status.online,
            activity=discord.CustomActivity(name=status),
        )
        log.info("status set to %r", status)
        try:
            async with session_scope() as session:
                await record_bot_activity(session, kind="status", text=status)
        except Exception:  # noqa: BLE001 — the status is set; this is only its record
            log.exception("couldn't record the startup status")

    async def _invent_status(self) -> str:
        """Ask the model for an in-character status; fall back if it can't."""
        try:
            async with session_scope() as session:
                p = await session.get(Persona, settings.target_guild_id)
            name = p.name if p else DEFAULT_PERSONA_NAME
            system = p.system_prompt if p else DEFAULT_SYSTEM_PROMPT
            tone = p.tone_notes if p else DEFAULT_TONE_NOTES
            si = f"You are {name}, an AI member of a Discord server.\n{system}\n\nVoice: {tone}".strip()
            result = await get_gemini().generate(
                contents=[types.Content(role="user", parts=[types.Part(text=_STATUS_PROMPT)])],
                system_instruction=si,
                temperature=1.0,
                max_output_tokens=30,
                source="status",
                timeout=30.0,  # per model, then the next one is asked
            )
            # Collapse any whitespace/newlines into one line, drop wrapping quotes.
            text = " ".join((result.text or "").split()).strip('"').strip()[:128]
            return text or random.choice(_FALLBACKS)
        except Exception:
            log.exception("status generation failed; using a fallback")
            return random.choice(_FALLBACKS)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Presence(bot))
