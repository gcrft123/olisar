"""CLI entry for the unified backend:  python -m olisar.runtime [--host H] [--port N]

Sets the per-user data directory BEFORE importing ``olisar.config`` (an lru_cached
singleton), then runs one of:

  (default)        one bot: the API (serving the dashboard) + the bot on one event loop.
                   The Docker image on a VM and a plain source run.
  --gateway        every bot on the install, each in its own worker process, behind one
                   console (olisar/runtime/gateway.py). What the desktop app runs.
  --worker ID      one bot of a gateway, on a private port. Started by the gateway only.
  --server-run DIR and --server-tool OP DIR
                   one bot on a Mac or Windows PC that's a server, and what the app asks
                   about it over SSH (olisar/runtime/server_tool.py).
  --sandbox-host   runs extension code for the backend that started it
                   (olisar/runtime/sandbox_host.py). Started by the extension sandbox only.

This module is the PyInstaller entry point inside the Electron app.
"""

from __future__ import annotations

import os
import sys
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

_LOG_FORMAT = "%(asctime)s %(levelname)-7s %(name)s: %(message)s"
_LOG_DATEFMT = "%H:%M:%S"


def _force_utf8_io() -> None:
    """Make stdout/stderr UTF-8 so logging never crashes the backend.

    Windows consoles default to a legacy code page (cp1252) that can't encode the
    symbols/emoji we log (e.g. ⚠ ✓). A single such ``print``/log otherwise raises
    UnicodeEncodeError and takes the whole backend down at startup — which on a
    fresh Windows install happened during DB seeding, so the app never started.
    Reconfiguring to UTF-8 (best-effort; stdout may be None when detached) fixes it
    platform-wide. macOS/Linux are already UTF-8, so this is a no-op there.
    """
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
        except Exception:
            pass


def _setup_logging(file: Path | None = None) -> None:
    """Log to the console, or to ``file``, which is kept from growing without end."""
    import logging

    handlers = None
    if file:
        from logging.handlers import RotatingFileHandler

        handlers = [RotatingFileHandler(file, maxBytes=5_000_000, backupCount=2, encoding="utf-8")]
    logging.basicConfig(level=logging.INFO, format=_LOG_FORMAT, datefmt=_LOG_DATEFMT, handlers=handlers)
    logging.getLogger("discord").setLevel(logging.WARNING)  # quiet the gateway chatter
    # Keep the last few thousand lines in memory so the dashboard's Settings → Logs
    # can show them (the packaged app has no console to scroll).
    from olisar import logbuffer

    logbuffer.install(_LOG_FORMAT, _LOG_DATEFMT)


def main() -> None:
    if sys.argv[1:2] == ["--sandbox-host"]:
        # A child that runs untrusted extension code: it needs no data dir, config or
        # logging, and the less it imports the faster it starts, so what only the backend
        # needs is imported below.
        from olisar.runtime.sandbox_host import main as sandbox_host

        sandbox_host()
        return
    if sys.argv[1:2] == ["--server-tool"]:  # polled, so it starts as light as it can too
        from olisar.runtime.server_tool import main as server_tool

        sys.exit(server_tool(sys.argv[2:]))
    import argparse
    import asyncio
    import gc
    import logging

    # Starting up only ever adds objects that last as long as the process, and the collector
    # keeps walking all of them to find that out. Whatever runs turns it back on once it serves.
    gc.disable()
    _force_utf8_io()  # before any print/log — a stray ⚠ otherwise crashes on Windows cp1252
    if sys.argv[1:2] == ["--server-run"]:
        from olisar.runtime.server_tool import serve

        serve(sys.argv[2], _setup_logging)
        return
    # Must run before anything imports olisar.config / opens the DB.
    from olisar.runtime import paths

    paths.bootstrap_env()
    _setup_logging()

    parser = argparse.ArgumentParser(prog="olisar.runtime")
    parser.add_argument("--host", default=os.environ.get("OLISAR_HOST", "127.0.0.1"))
    parser.add_argument(
        "--port", type=int, default=int(os.environ.get("OLISAR_PORT", "8000"))
    )
    parser.add_argument("--gateway", action="store_true", help="run every bot, one console")
    parser.add_argument("--worker", metavar="PROFILE_ID", help=argparse.SUPPRESS)
    args = parser.parse_args()

    if args.worker:
        from olisar.runtime.server import run_worker

        main_coro = run_worker(args.worker)
    elif args.gateway:
        from olisar.runtime.bot_process import head_start

        first = head_start(args.port)
        from olisar.runtime.gateway import run as run_gateway

        main_coro = run_gateway(args.host, args.port, first)
    else:
        from olisar.runtime.server import run

        main_coro = run(args.host, args.port)
    try:
        asyncio.run(main_coro)
    except KeyboardInterrupt:
        pass
    if args.gateway or args.worker:
        # Everything is closed and written by now. Taking the interpreter apart after that is
        # most of what quitting the desktop app used to wait for, in each process in turn.
        logging.shutdown()
        for stream in (sys.stdout, sys.stderr):
            try:
                stream.flush()
            except Exception:  # detached, or whoever was reading has gone
                pass
        os._exit(0)


if __name__ == "__main__":
    main()
