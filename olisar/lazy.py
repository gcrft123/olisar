"""Modules that load on first use.

``google-genai``, ``discord``, ``asyncssh`` and ``aiohttp`` were more than half of what a bot's
process imported before it could answer the console, whose first requests need none of them (a
desktop bot hosted on a server never does). A module that needs one only inside its functions
names it through ``lazy``, and pays for it when one of those functions runs. ``BotSupervisor``
loads the ones a reply needs, off the event loop, before it starts a bot.

The ``TYPE_CHECKING`` half isn't only for type checkers: PyInstaller finds what to bundle by
reading import statements, and a name in a string isn't one. ::

    if TYPE_CHECKING:
        from google.genai import types
    else:
        types = lazy("google.genai.types")
"""

from __future__ import annotations

import importlib
from types import ModuleType
from typing import Any


class _Lazy(ModuleType):
    """Stands in for a module, reading every attribute off the real one."""

    def __getattr__(self, name: str) -> Any:
        return getattr(importlib.import_module(self.__name__), name)


def lazy(name: str) -> Any:
    """The module ``name``, imported when something is first read from it."""
    return _Lazy(name)
