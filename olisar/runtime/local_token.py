"""This launch's local token (what it's for is in :mod:`api.trust`). Stdlib-only, so the gateway
can hand it to its first bot before it has loaded a web framework."""

from __future__ import annotations

import os
import secrets

LOCAL_TOKEN_ENV = "OLISAR_LOCAL_TOKEN"


def local_token() -> str:
    """This launch's local token. Minted on first use when the process wasn't handed one, and
    put in the environment so the bot processes a gateway starts share it."""
    token = os.environ.get(LOCAL_TOKEN_ENV, "").strip()
    if not token:
        token = secrets.token_urlsafe(32)
        os.environ[LOCAL_TOKEN_ENV] = token
    return token


def local_token_was_handed_in() -> bool:
    """Whether a parent (the desktop shell) gave this process its token."""
    return bool(os.environ.get(LOCAL_TOKEN_ENV, "").strip())
