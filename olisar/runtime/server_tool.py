"""What runs on a Mac or a Windows PC that hosts a bot, next to the bot.

There's no Docker there. The computer has the backend the desktop app ships, and this module
does what Compose and ``deploy/olisar-update.sh`` do on Linux. ``olisar/runtime/__main__.py``
starts it two ways:

  --server-run DIR            the bot in DIR, until it's told to stop. Started by the supervisor
                              (``supervise.sh`` or ``supervise.ps1``, one per account).
  --server-tool OP DIR ...    one operation on the bot in DIR, answered with one line of JSON.
                              Run over SSH by :mod:`olisar.runtime.native`.

An install is a folder in the account's home, with the same names and rules as on Linux:

  .env              the bot's configuration
  server.json       {"port", "tag", "previous"}: the release it's on, and the one before
  app/<tag>/        unpacked releases, those two only
  data/             the bot's data directory
  logs/             olisar.log (rotating), console.log, what the latest run printed,
                    and console-before.log, what the one before it did
  off               there when the operator stopped it
  restart           a random string: a running bot exits when it changes, to be started again
  run.json          {"pid", "tag", "port", "started_at", "restart"}, by the running bot
  run.lock          locked by the running bot for as long as it lives. This, not a process id,
                    is how anything here knows whether it's up: a pid means nothing after a
                    reboot, and Windows has no way to ask about one without risk.
  last-update.json  what the last update did, as olisar-update.sh writes it
  applying.json     {"tag", "before"}: an update moved the bot to ``tag``, and nothing has seen
                    it healthy there yet. ``before`` is what server.json said until then.
  apply.lock        locked by an update for as long as it runs, so there's one at a time

``status`` is polled, so only the standard library is imported until an operation needs more.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from olisar.versioning import display, is_newer, same_version

MARK = "__OLISAR_JSON__"  # what the answer's line starts with
FIRST_PORT = 8790
HEALTH_TIMEOUT = 420   # seconds a release gets to pass its health check, as olisar-update.sh gives it
UP_TIMEOUT = 60        # for the supervisor to start a bot (it waits 10 s between starts of one)
STOP_TIMEOUT = 30      # for a bot to exit by itself
SERVICE_DOWN = "Olisar's service isn't running on that computer, so the bot can't start. Restart the computer, or set the server up again."
BUSY = "The server is in the middle of another update. Try again in a few minutes."
STOPPED = "was stopped"

# The file a Tailscale device's keys are in, in its state directory.
NODE_STATE = "tailscaled.state"
_FUNNEL_LINES = re.compile(r"olisar\.tunnel|olisar\.api\.tunnel|tailscale|funnel|ts\.net|OLISAR_FUNNEL_(URL|ERROR)", re.I)


def parse_env(text: str) -> dict[str, str]:
    """``KEY=value`` lines of a ``.env`` (comments and blanks skipped)."""
    out: dict[str, str] = {}
    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        out[key.strip()] = value.strip().strip('"').strip("'")
    return out


def finalize_db(db_path: str, new_kb: str) -> None:
    """Merge any WAL into the main file (so the single ``.db`` is self-contained) and
    re-point every uploaded doc at ``new_kb/<its file name>``, where a move put it.
    ``new_kb=""`` only merges. Plain ``sqlite3``, no vec extension needed: it only touches
    ``kb_source`` rows and the journal mode, never the vec0 virtual tables."""
    import sqlite3

    con = sqlite3.connect(db_path, timeout=60)
    try:
        con.execute("PRAGMA journal_mode=DELETE")  # checkpoint the WAL, drop -wal/-shm
        new = new_kb.rstrip("/")
        if new:
            rows = con.execute("SELECT id, uri FROM kb_source WHERE type = 'doc'").fetchall()
            for row_id, uri in rows:
                name = doc_name(uri)
                if name:
                    con.execute("UPDATE kb_source SET uri = ? WHERE id = ?", (f"{new}/{name}", row_id))
        con.commit()
    finally:
        con.close()


def doc_name(uri: str) -> str:
    """The file name of a stored doc path, from any system (a server's may be Windows)."""
    return (uri or "").replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]


def _now() -> str:
    stamp = datetime.now(timezone.utc)
    return stamp.strftime("%Y-%m-%dT%H:%M:%S.") + f"{stamp.microsecond // 1000:03d}Z"


def _read_json(path: Path) -> dict:
    try:
        found = json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def _write(path: Path, text: str) -> None:
    """Replace ``path`` in one step, so nothing reads half of it. Windows refuses to while
    another process has it open, which is only ever for a moment."""
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    tmp.write_text(text, "utf-8")
    for tries in range(20):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if tries == 19:
                raise
            time.sleep(0.1)


def _tail(path: Path, lines: int) -> list[str]:
    try:
        with path.open("rb") as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - 512 * 1024))
            found = f.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return []
    # The link that signs a browser on that computer in is printed at every start.
    return [ln for ln in found if "/auth/local?token=" not in ln][-lines:]


class Install:
    """One bot's folder on this computer."""

    def __init__(self, path: str | Path) -> None:
        self.dir = Path(path).resolve()
        self.data = self.dir / "data"
        self.logs = self.dir / "logs"
        self.off = self.dir / "off"

    # ── what's deployed ──────────────────────────────────────────────────────────

    def config(self) -> dict:
        return _read_json(self.dir / "server.json")

    def save(self, **changes) -> None:
        cfg = {**self.config(), **changes}
        cfg["port"] = cfg.get("port") or self._new_port()
        _write(self.dir / "server.json", json.dumps(cfg) + "\n")

    def _new_port(self) -> int:
        """One that no other bot in this home folder has."""
        others = {_read_json(p).get("port") for p in self.dir.parent.glob("olisar*/server.json")}
        port = FIRST_PORT
        while port in others:
            port += 1
        return port

    def prune(self, keep: str = "") -> None:
        """Delete every release but the current one, the one before it, ``keep`` and the one this
        runs from: Windows keeps the files that are in use, which leaves half a release behind."""
        cfg, own = self.config(), _bundle()
        for path in (self.dir / "app").iterdir():
            if path.name not in (cfg.get("tag"), cfg.get("previous"), keep) and path != own:
                shutil.rmtree(path, ignore_errors=True)

    # ── the running bot ──────────────────────────────────────────────────────────

    def lock(self, name: str = "run.lock"):
        """The running bot's lock, held until the returned file is closed (which the end of the
        process does), or None when a running bot has it. ``apply.lock`` is an update's."""
        f = open(self.dir / name, "ab")  # noqa: SIM115 — returned open
        try:
            if os.name == "nt":
                import msvcrt

                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            f.close()
            return None
        return f

    def running(self) -> bool:
        if not self.dir.is_dir():
            return False
        held = self.lock()
        if held is None:
            return True
        held.close()
        return False

    def run_info(self) -> dict:
        """What the latest run wrote about itself, whether or not it's still up."""
        return _read_json(self.dir / "run.json")

    def restart_id(self) -> str:
        try:
            return (self.dir / "restart").read_text("utf-8").strip()
        except OSError:
            return ""

    def answers(self) -> bool:
        """Whether the bot's console passes its health check."""
        port = self.run_info().get("port") or 0
        # No proxy: one set in the environment has no business with loopback.
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            with opener.open(f"http://127.0.0.1:{port}/api/health", timeout=3) as resp:
                return resp.status == 200
        except (OSError, ValueError):
            return False

    def bounce(self) -> str:
        """Have the bot started again, or for the first time, and return the id that run will
        carry in ``run.json``."""
        restart = self._new_run()
        self.off.unlink(missing_ok=True)
        return restart

    def _new_run(self) -> str:
        """``bounce`` for a bot that's on: one that's been stopped since stays stopped."""
        restart = secrets.token_hex(8)
        _write(self.dir / "restart", restart)
        return restart

    def _tried_since(self, when: float) -> bool:
        """Whether the supervisor has tried to start the bot since: it empties console.log."""
        try:
            return (self.logs / "console.log").stat().st_mtime >= when
        except OSError:
            return False

    def wait_started(self, restart: str | None = None) -> str:
        """"" once the bot is running (the run asked for as ``restart``), else why it isn't."""
        began, wall = time.monotonic(), time.time()
        while time.monotonic() - began < UP_TIMEOUT:
            if self.running() and restart in (None, self.run_info().get("restart")):
                return ""
            time.sleep(0.5)
        return "The bot stops as soon as it starts." if self._tried_since(wall) else SERVICE_DOWN

    def wait_healthy(self, tag: str, restart: str | None) -> str:
        """"" once the run asked for as ``restart`` (None: any run) is up on ``tag`` and healthy,
        else why not."""
        began, wall, starts = time.monotonic(), time.time(), set()
        while (waited := time.monotonic() - began) < HEALTH_TIMEOUT:
            if self.off.exists():
                return STOPPED
            run = self.run_info()
            there = run.get("tag") == tag and restart in (None, run.get("restart"))
            if there:
                starts.add((run.get("started_at"), run.get("pid")))
                up = self.running()
                if up and self.answers():
                    return ""
                if len(starts) >= 3 and not up:
                    return "keeps stopping"
                # With no run asked for, this one may have ended before the wait began.
                there = restart is not None or up or self._tried_since(wall)
            if not there and waited > UP_TIMEOUT:
                return "stops as soon as it starts" if self._tried_since(wall) else SERVICE_DOWN
            time.sleep(1)
        return f"didn't start within {HEALTH_TIMEOUT // 60} minutes"

    def stop(self) -> None:
        """Stop the bot and keep it stopped, and return once it's gone."""
        self.off.touch()
        deadline = time.monotonic() + STOP_TIMEOUT
        while self.running():
            if time.monotonic() > deadline:
                self._kill()
                time.sleep(1)
                if self.running():
                    raise RuntimeError("The bot didn't stop.")
                return
            time.sleep(0.3)

    def _kill(self) -> None:
        from olisar.runtime.tunnel import reap_stale_helper

        pid = int(self.run_info().get("pid") or 0)  # it holds the lock, so the pid is still its
        if pid <= 0:
            return
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True, check=False)
        else:
            with contextlib.suppress(OSError):
                os.kill(pid, signal.SIGKILL)
        reap_stale_helper(str(self.data / "tailscale"))

    # ── operations ───────────────────────────────────────────────────────────────

    def status(self) -> dict:
        """The control panel's view. The keys are ``remote.parse_probe``'s, less the ones the
        app works out from them."""
        cfg, up, healthy = self.config(), self.running(), False
        run = self.run_info() if up else {}
        state = "running" if up else "exited" if self.off.exists() or not cfg else "restarting"
        health = ""
        if up:
            healthy = self.answers()
            health = "healthy" if healthy else "starting"
            try:
                age = datetime.now(timezone.utc) - datetime.fromisoformat(run["started_at"].replace("Z", "+00:00"))
                if not healthy and age.total_seconds() > HEALTH_TIMEOUT:
                    health = "unhealthy"
            except (KeyError, ValueError):
                pass
        log = _tail(self.logs / "olisar.log", 40)
        if not up:  # why it stopped may only be on the console
            log += self._console(20)
        return {
            "ok": True, "state": state, "health": health, "started_at": run.get("started_at", ""),
            "health_at": _now() if healthy else "", "version": run.get("tag") or cfg.get("tag") or "",
            "published": _read_json(self.data / "state.json"), "logs": "\n".join(log),
            "applying": self._unfinished(cfg),
        }

    def _unfinished(self, cfg: dict) -> str:
        """The release an update moved the bot to and was cut off before finishing, or "". An
        update that's still running will finish it."""
        if not self._cut_off(cfg):
            return ""
        held = self.lock("apply.lock")
        if held is None:
            return ""
        held.close()
        return cfg.get("tag") or ""

    def _console(self, lines: int) -> list[str]:
        """The end of what the latest run printed, after the end of what the one before it did:
        a bot that keeps crashing may only be starting on its next try. Windows keeps errors in
        a second file."""
        before, latest = (
            _tail(self.logs / f"console{run}.log", lines) + _tail(self.logs / f"console-error{run}.log", lines)
            for run in ("-before", "")
        )
        return latest if before == latest else before + latest

    def read_logs(self, which: str, lines: int) -> dict:
        found = _tail(self.logs / "olisar.log.1", 20000) + _tail(self.logs / "olisar.log", 20000)
        if which == "funnel":
            found = [ln for ln in found if _FUNNEL_LINES.search(ln)]
        elif not self.running():
            found += self._console(50)
        return {"ok": True, "logs": "\n".join(found[-lines:])}

    def power(self, action: str) -> dict:
        if not self.config().get("tag"):
            return {"ok": False, "error": "There's no Olisar install on the server."}
        if action == "stop":
            self.stop()
            return {"ok": True}
        if action == "restart":
            why = self.wait_started(self.bounce())
        else:
            self.off.unlink(missing_ok=True)
            why = self.wait_started()
        return {"ok": not why, "error": why}

    def bot_on(self) -> dict:
        """Turn the Discord bot on in the running backend, as its console's power button does.
        The answer is the one ``remote.parse_bot_on`` reads."""
        if not self.running():
            return {"ok": False, "error": "The server is not running."}
        try:
            token = (self.data / "local-token").read_text("utf-8").strip()
        except OSError:
            token = ""
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.run_info().get('port')}/api/bot/local", data=b'{"on": true}', method="POST",
            headers={"Content-Type": "application/json", "X-Olisar-Local": token},
        )
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            with opener.open(req, timeout=25) as resp:
                body = json.loads(resp.read().decode() or "{}")
        except urllib.error.HTTPError as exc:
            return {"ok": False, "status": exc.code}
        except OSError:
            return {"ok": False, "error": "The server is still starting. Try again in a minute."}
        return {"ok": True, "running": bool(body.get("running"))}

    def activity(self) -> dict:
        if not self.running():
            return {"ok": False, "error": "The server isn't running."}
        os.environ.update(OLISAR_DATA_DIR=str(self.data), OLISAR_NO_DOTENV="1")
        from olisar import activity

        return activity.collect(port=self.run_info().get("port"))

    def import_data(self) -> dict:
        """Put the database, documents and Tailscale device in ``import/`` in place of the bot's,
        which is left stopped: the app that sent them may have given up on the move by now."""
        new = self.dir / "import"
        if not (new / "olisar.db").is_file():
            return {"ok": False, "error": "The bot's data didn't reach the server."}
        kb = self.data / "kb_uploads"
        finalize_db(str(new / "olisar.db"), kb.as_posix())  # before anything is replaced
        self.stop()
        self.data.mkdir(exist_ok=True)
        for name in ("olisar.db", "olisar.db-wal", "olisar.db-shm"):
            (self.data / name).unlink(missing_ok=True)
        os.replace(new / "olisar.db", self.data / "olisar.db")
        shutil.rmtree(kb, ignore_errors=True)
        if (new / "kb_uploads").is_dir():
            shutil.copytree(new / "kb_uploads", kb, dirs_exist_ok=True)
        if (new / "tailscale" / NODE_STATE).is_file():
            shutil.rmtree(self.data / "tailscale", ignore_errors=True)
            shutil.copytree(new / "tailscale", self.data / "tailscale", dirs_exist_ok=True)
        shutil.rmtree(new, ignore_errors=True)
        return {"ok": True}

    def apply(self, tag: str, *, start: bool = False) -> dict:
        """Move the bot onto ``tag``, which is already unpacked in ``app/``, and go back to the
        release it was on if the new one isn't healthy. The counterpart of olisar-update.sh,
        with its statuses and its rules: never to an older release, and a stopped bot is moved
        but stays stopped, unless ``start``.

        One at a time. A second one would start the bot again, and the first, waiting for the
        run it had asked for, would take that for a release that doesn't start and undo it."""
        held = self.lock("apply.lock")
        for _ in range(20):  # a status check takes the lock for an instant
            if held is not None:
                break
            time.sleep(0.25)
            held = self.lock("apply.lock")
        if held is None:
            return {"ok": False, "error": BUSY}
        try:
            return self._apply(tag, start)
        finally:
            held.close()

    def _apply(self, tag: str, start: bool) -> dict:
        cfg = self.config()
        current = cfg.get("tag") or ""
        on = bool(current) and not self.off.exists()
        try:
            if current and is_newer(current, tag):
                return self._stay(tag, current, "server-ahead", start, on,
                                  f"the server is on {display(current)}, which is newer than {display(tag)}")
            if current and same_version(current, tag):
                if cut_off := self._cut_off(cfg):
                    return self._finish(current, cut_off["before"], start)
                return self._stay(tag, current, "up-to-date", start, on, f"already on {tag}")
            waits = on or start
            if current and waits:
                # Before server.json, so that there's no moment it says ``tag`` without this.
                before = {"tag": current, "previous": cfg.get("previous") or ""}
                _write(self.dir / "applying.json", json.dumps({"tag": tag, "before": before}) + "\n")
            else:
                self._settle()
            self.save(tag=tag, previous=current)
            if not waits:
                return self._report(tag, True, "staged", f"set to {tag}; the bot is stopped, so it wasn't started", updated=True)
            return self._conclude(tag, cfg, self.wait_healthy(tag, self.bounce()))
        finally:
            # Written by the app before the download, for the console's "Updating…".
            (self.data / "updating.json").unlink(missing_ok=True)

    def _conclude(self, tag: str, before: dict, why: str, keep: str = "") -> dict:
        """What an update does once it knows how the bot's start on ``tag`` went. Only then is
        it no longer under way: ended anywhere before this, the next one picks it up."""
        if not why:
            self.prune()
            report = self._report(tag, True, "updated", f"updated to {tag} and healthy", updated=True)
        elif why == STOPPED:
            report = self._report(tag, False, "stopped", f"set to {tag}, but the bot was stopped before it was up", updated=True)
        else:
            report = self._roll_back(tag, before, why, keep)
        self._settle()
        return report

    # ── an update that was cut off ───────────────────────────────────────────────
    # The tool was killed while it waited for the bot, or the computer went down. server.json
    # already names the new release, so without a record every later update would find the
    # bot on it and leave it there, started or not.

    def _cut_off(self, cfg: dict) -> dict:
        """``applying.json``, when it's about the release in ``cfg``, else {}. One about
        another release is left from an update that was cut off while it went back."""
        record = _read_json(self.dir / "applying.json")
        before = record.get("before")
        about = record.get("tag") and record.get("tag") == cfg.get("tag")
        return record if about and isinstance(before, dict) and before.get("tag") else {}

    def _settle(self) -> None:
        """Nothing is under way any more. Windows refuses to delete a file while another
        process reads it, which is only ever for a moment."""
        for _ in range(20):
            try:
                (self.dir / "applying.json").unlink(missing_ok=True)
                return
            except OSError:
                time.sleep(0.1)

    def confirm(self, tag: str) -> None:
        """For the bot running ``tag``, over and over: once it's healthy, an update to ``tag``
        is over, whether or not its tool lived to see it. Without this, a bot that stopped
        weeks later for another reason would be taken back to the release before."""
        if _read_json(self.dir / "applying.json").get("tag") == tag and self.answers():
            self._settle()

    def _finish(self, tag: str, before: dict, start: bool) -> dict:
        """Finish the update to ``tag`` that was cut off, as it would have: the bot hasn't been
        healthy on ``tag`` yet (see ``confirm``). A bot that's up isn't started again, since it
        may be about to be, and any run of it will do."""
        if self.off.exists() and not start:
            why = STOPPED
        else:
            why = self.wait_healthy(tag, self.bounce() if start else None)
        if why == SERVICE_DOWN:  # nothing can start, so nothing was learned about ``tag``
            return self._report(tag, False, "unhealthy", why, why=why, log=self._last_log())
        if not (self.dir / "app" / before["tag"]).is_dir():
            before = {}
        # This may run from the release before, and ``tag`` is left whole as it is when it
        # goes back by itself: its bot may not have let go of every file yet.
        return self._conclude(tag, before, why, keep=tag)

    def _stay(self, tag: str, current: str, status: str, start: bool, on: bool, message: str) -> dict:
        if not start:
            return self._report(tag, True, status, message)
        # A redeploy has just written a new .env, which only a new run reads.
        why = self.wait_healthy(current, self.bounce())
        if why:
            return self._report(tag, False, "unhealthy", f"{message}, but the bot {why}", why=why, log=self._last_log())
        if on:
            return self._report(tag, True, status, f"{message}; applied its configuration")
        return self._report(tag, True, "started", f"{message}; started the bot")

    def _roll_back(self, tag: str, before: dict, why: str, keep: str = "") -> dict:
        log = self._last_log()
        if not before.get("tag"):
            return self._report(tag, False, "unhealthy", f"{tag} {why}, and there's no earlier release to go back to", why=why, log=log)
        self.save(tag=before["tag"], previous=before.get("previous") or "")
        still = self.wait_healthy(before["tag"], self._new_run())
        self.prune(keep)
        status, message = (
            ("rollback-unhealthy", f"{tag} {why}, and going back to {before['tag']} didn't fix it") if still not in ("", STOPPED)
            else ("rolled-back", f"{tag} {why}; went back to {before['tag']}")
        )
        return self._report(tag, False, status, message, why=why, log=log, rolled_back=True)

    def _last_log(self) -> str:
        return self.status()["logs"]

    def _report(
        self, tag: str, ok: bool, status: str, message: str, *, why: str = "", log: str = "",
        updated: bool = False, rolled_back: bool = False,
    ) -> dict:
        if why == SERVICE_DOWN:
            message = why
        report = {
            "ok": ok, "status": status, "message": message, "tag": tag, "digest": "", "previous_digest": "",
            "rolled_back": rolled_back, "updated": updated, "at": _now(),
        }
        _write(self.dir / "last-update.json", json.dumps(report, indent=2) + "\n")
        # ``reason`` is a sentence that says more than the status can.
        return {**report, "log": log, "reason": why if why == SERVICE_DOWN else ""}

    # ── being the running bot ────────────────────────────────────────────────────

    def listen(self) -> socket.socket:
        """A socket on this install's port, or on the next free one if something else on this
        computer has taken it. Loopback only: unlike a container's, this port is on someone's
        own computer."""
        first = int(self.config().get("port") or FIRST_PORT)
        for port in [*range(first, first + 50), 0]:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            if os.name != "nt":  # there it would share the port with whoever has it
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                sock.bind(("127.0.0.1", port))
                return sock
            except OSError:
                sock.close()
        raise RuntimeError("No free port to serve the console on.")

    def told_to_stop(self, tag: str, restart: str) -> bool:
        """Whether the run that started on ``tag`` as ``restart`` should end: the operator
        stopped the bot, asked for a new run, moved it to another release, or removed it."""
        if self.off.exists() or self.restart_id() != restart or not (self.dir / "server.json").exists():
            return True
        return (self.config().get("tag") or tag) != tag


def _bundle() -> Path | None:
    """The unpacked release this process runs from, ``app/<tag>``."""
    return Path(sys.executable).resolve().parents[1] if getattr(sys, "frozen", False) else None


def serve(path: str, setup_logging) -> None:
    """Run the bot in ``path`` until ``Install.told_to_stop``, the way the Docker image runs one."""
    install = Install(path)
    bundle = _bundle()
    # Before the .env: a change to that is always followed by a new restart id.
    restart = install.restart_id()
    tag = bundle.name if bundle else install.config().get("tag") or ""
    held = install.lock()
    for _ in range(20):  # a status check takes the lock for an instant
        if held is not None:
            break
        time.sleep(0.25)
        held = install.lock()
    if held is None:
        print("This bot is already running.", flush=True)
        return

    os.environ.update(parse_env((install.dir / ".env").read_text("utf-8")))
    for name in ("OLISAR_HOME", "DATABASE_PATH"):
        os.environ.pop(name, None)
    os.environ.update(OLISAR_DATA_DIR=str(install.data), OLISAR_HEADLESS="1", OLISAR_NO_DOTENV="1")
    if bundle:
        os.environ["OLISAR_FUNNEL"] = str(bundle / ("olisar-funnel.exe" if os.name == "nt" else "olisar-funnel"))
    from olisar.runtime import paths

    paths.bootstrap_env()
    install.logs.mkdir(exist_ok=True)
    setup_logging(install.logs / "olisar.log")
    sock = install.listen()
    port = sock.getsockname()[1]
    _write(install.dir / "run.json", json.dumps(
        {"pid": os.getpid(), "tag": tag, "port": port, "started_at": _now(), "restart": restart}))

    import asyncio

    from olisar.runtime import server

    async def run() -> None:
        stop, loop = asyncio.Event(), asyncio.get_running_loop()

        def watch() -> None:
            while not install.told_to_stop(tag, restart):
                with contextlib.suppress(Exception):  # this thread is also how the bot is stopped
                    install.confirm(tag)
                time.sleep(1)
            loop.call_soon_threadsafe(stop.set)
            # ``stop`` is only looked at once the database is ready, and closing down can hang.
            threading.Timer(server.SHUTDOWN_DEADLINE, server._exit_now).start()

        threading.Thread(target=watch, name="olisar-server-watch", daemon=True).start()
        await server.run("127.0.0.1", port, sock=sock, stop=stop)

    try:
        asyncio.run(run())
    finally:
        held.close()


def _operate(op: str, path: str, args: list[str]) -> dict:
    install = Install(path)
    if op == "status":
        return install.status()
    if op == "logs":
        return install.read_logs(args[0], int(args[1]))
    if op == "power":
        return install.power(args[0])
    if op == "bot-on":
        return install.bot_on()
    if op == "activity":
        return install.activity()
    if op == "import":
        return install.import_data()
    if op == "apply":
        return install.apply(args[args.index("--tag") + 1], start="--start" in args)
    raise ValueError(f"unknown operation: {op}")


def _say(answer: dict) -> None:
    sys.stdout.write(f"{MARK}{json.dumps(answer)}\n")
    sys.stdout.flush()


def main(argv: list[str]) -> int:
    op, path, *args = argv
    if op == "activity":
        # Under the app's own limit (remote.ACTIVITY_RUN_TIMEOUT), so a stuck read ends here.
        def give_up() -> None:
            _say({"ok": False, "error": "The server took too long to read its activity."})
            os._exit(1)

        timer = threading.Timer(10, give_up)
        timer.daemon = True
        timer.start()
    try:
        answer = _operate(op, path, args)
    except Exception as exc:  # noqa: BLE001 — the app shows it; a traceback helps nobody
        answer = {"ok": False, "error": str(exc) or type(exc).__name__}
    _say(answer)
    return 0
