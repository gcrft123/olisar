"""The global ban list's sync with the registry.

Run:  uv run python -m unittest tests.test_ban_sync -v

It runs every 90 seconds on every bot. Each sync used to build an HTTP client, and with it a
TLS context, and open a new connection for one small GET. They share one now. What can't
change: a failed sync leaves the last good list in force, and a good one replaces it.
"""

from __future__ import annotations

import asyncio
import json
import unittest
from unittest import mock

from olisar import moderation


class BanSyncTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.connections = 0
        self.requests = 0
        self.status = 200
        self.bans: object = ["1", "2"]
        self.hang_up = False
        self.server = await asyncio.start_server(self._serve, "127.0.0.1", 0)
        port = self.server.sockets[0].getsockname()[1]
        for patcher in (
            mock.patch.object(moderation.settings, "registry_url", f"http://127.0.0.1:{port}"),
            mock.patch.object(moderation, "_banned", set()),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    async def asyncTearDown(self) -> None:
        await moderation.close()
        self.server.close()

    async def _serve(self, reader, writer) -> None:
        self.connections += 1
        try:
            while await reader.readuntil(b"\r\n\r\n"):
                self.requests += 1
                body = json.dumps({"bans": self.bans}).encode()
                writer.write(b"HTTP/1.1 %d X\r\nContent-Length: %d\r\n\r\n" % (self.status, len(body)) + body)
                await writer.drain()
                if self.hang_up:
                    break
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            writer.close()

    async def test_syncs_share_a_connection(self) -> None:
        for _ in range(3):
            self.assertTrue(await moderation.sync_bans())
        self.assertEqual((self.requests, self.connections), (3, 1))

    async def test_a_ban_and_an_unban_both_take_effect(self) -> None:
        await moderation.sync_bans()
        self.assertTrue(moderation.is_banned(1))
        self.bans = ["2", "3", "junk", None]
        await moderation.sync_bans()
        self.assertEqual(moderation.banned_ids(), {2, 3})

    async def test_a_failed_sync_keeps_the_last_list(self) -> None:
        await moderation.sync_bans()
        self.status = 503
        self.bans = []
        self.assertFalse(await moderation.sync_bans())
        self.server.close()
        await moderation.close()
        self.assertFalse(await moderation.sync_bans())
        self.assertEqual(moderation.banned_ids(), {1, 2})

    async def test_a_connection_the_registry_closed_is_replaced(self) -> None:
        self.hang_up = True
        await moderation.sync_bans()
        await asyncio.sleep(0.05)
        self.bans = ["9"]
        self.assertTrue(await moderation.sync_bans())
        self.assertEqual(moderation.banned_ids(), {9})


class NewLoopTests(unittest.TestCase):
    def test_a_new_event_loop_gets_a_new_client(self) -> None:
        async def client():
            return moderation._http()

        self.assertIsNot(asyncio.run(client()), asyncio.run(client()))


if __name__ == "__main__":
    unittest.main()
