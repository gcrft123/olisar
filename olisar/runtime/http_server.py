"""uvicorn, stopping when it's told to.

uvicorn's server looks at ``should_exit`` ten times a second. Quitting the desktop app stops a
gateway and every bot behind it, and each of those waits added up. This one is woken instead,
and with nothing to poll for it ticks once a second (uvicorn refreshes the Date header then).
"""

from __future__ import annotations

import asyncio
import contextlib

import uvicorn

_TICK = 1.0


class Server(uvicorn.Server):
    def __init__(self, config: uvicorn.Config) -> None:
        super().__init__(config)
        self._loop = asyncio.get_running_loop()
        self.stopping = asyncio.Event()  # for whatever else should wind down alongside it

    def stop(self) -> None:
        """Shut down gracefully, starting now. Call from the event loop."""
        self.should_exit = True
        self.stopping.set()

    def handle_exit(self, sig, frame) -> None:  # a signal handler: the loop may be asleep
        super().handle_exit(sig, frame)
        self._loop.call_soon_threadsafe(self.stopping.set)

    async def main_loop(self) -> None:
        while not await self.on_tick(0):
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(self.stopping.wait(), _TICK)
