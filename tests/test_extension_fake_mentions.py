"""host.generate must not hand an extension a mention the model made up.

Reported from a live server: Welcome posted "<@566350303352324106> welcome to rni
<@xachilles1x>" for a member whose username is xachilles1x. welcome.js prepends the real
mention; the model wrote the second one from the username in its task. Discord resolves
only <@digits>, so the server saw the brackets printed around the name.
"""

from __future__ import annotations

import unittest
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

from olisar.persona import SPLIT_MARKER
from olisar.sandbox.capabilities import Invocation, dispatch


class _Gemini:
    def __init__(self, text: str) -> None:
        self.text = text

    async def generate(self, **_):
        return SimpleNamespace(text=self.text)


class FakeMentions(unittest.IsolatedAsyncioTestCase):
    async def _generate(self, reply: str, **opts) -> Any:
        inv = Invocation(ext_key="t", permissions={"model.generate"}, guild_id=1)
        with patch("olisar.gemini.client.get_gemini", return_value=_Gemini(reply)):
            return await dispatch(inv, "generate", "run", [{"task": "say hi", **opts}])

    async def test_the_reported_greeting(self):
        self.assertEqual(
            await self._generate("welcome to rni <@xachilles1x>", split=True),
            ["welcome to rni xachilles1x"],
        )

    async def test_without_split(self):
        self.assertEqual(
            await self._generate("hey <@Achilles>, <@!rook> and <@&mods> say hi"),
            "hey Achilles, rook and mods say hi",
        )

    async def test_a_display_name_with_spaces(self):
        self.assertEqual(
            await self._generate("welcome <@ x Achilles x >!"), "welcome x Achilles x!"
        )

    async def test_real_mentions_stay(self):
        text = "hi <@566350303352324106>, <@!566350303352324106> and <@&1234>"
        self.assertEqual(await self._generate(text), text)

    async def test_across_a_break(self):
        self.assertEqual(
            await self._generate(f"<@xachilles1x> huh{SPLIT_MARKER}welcome <@123>", split=True),
            ["xachilles1x huh", "welcome <@123>"],
        )


if __name__ == "__main__":
    unittest.main()
