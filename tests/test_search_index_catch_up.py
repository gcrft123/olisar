"""Messages stored before the search index existed get indexed at startup.

Run:  uv run python -m unittest tests.test_search_index_catch_up -v

The catch-up looked for what was missing by asking the index for its rowids. An
external-content index answers that from the content table, so nothing was ever missing: it
read every message on every start and indexed none.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from sqlalchemy import text

from olisar.db import engine
from olisar.memory.vectors import create_fts_tables

MATCH = "SELECT rowid FROM search_message_fts WHERE search_message_fts MATCH 'hello' ORDER BY rowid"


class SearchIndexCatchUpTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        engine.pin_database(str(Path(tmp.name) / "bot.db"))

    async def asyncTearDown(self) -> None:
        await engine.reset_engine()
        engine.pin_database(None)

    async def test_older_messages_are_indexed_once(self) -> None:
        async with engine.get_engine().begin() as conn:
            await conn.execute(text("CREATE TABLE search_message (id INTEGER PRIMARY KEY, content TEXT)"))
            await conn.execute(text("INSERT INTO search_message VALUES (1, 'hello there'), (2, 'bye'), (3, 'hello')"))
            for _ in range(2):  # every start runs it
                await create_fts_tables(conn)
                self.assertEqual([r[0] for r in await conn.execute(text(MATCH))], [1, 3])
            # Still in step with the triggers: a new row isn't indexed twice, a deleted one goes.
            await conn.execute(text("INSERT INTO search_message VALUES (4, 'hello again')"))
            await conn.execute(text("DELETE FROM search_message WHERE id = 1"))
            await create_fts_tables(conn)
            self.assertEqual([r[0] for r in await conn.execute(text(MATCH))], [3, 4])
            await conn.execute(text(
                "INSERT INTO search_message_fts(search_message_fts, rank) VALUES ('integrity-check', 1)"
            ))


if __name__ == "__main__":
    unittest.main()
