"""Running shell code on a server over an open SSH connection, whatever shell its account uses.

The layer under :mod:`olisar.runtime.remote` (Linux) and :mod:`olisar.runtime.native` (macOS and
Windows). Nothing here opens a connection or knows what Olisar keeps on a server.
"""

from __future__ import annotations

import asyncio
import base64
import re
from types import SimpleNamespace
from typing import TYPE_CHECKING

from olisar.lazy import lazy
from olisar.runtime import machine

if TYPE_CHECKING:
    import asyncssh
else:
    asyncssh = lazy("asyncssh")

_OUT = "__OLISAR_OUT__"


async def bash(conn, script: str, *, timeout: float, shell: str = "bash"):
    """Run ``script`` on the server: ``stdout``, ``stderr`` and ``exit_status``.

    It goes to bash over stdin, because sshd gives a command to the account's own shell, and
    fish or csh would read the quoting differently. The braces have bash read all of it before
    running any, with nothing left on stdin for a command in it to swallow. Whatever the
    account's startup files print comes before the marker, and is dropped."""
    docker = machine.DOCKER_PRELUDE if re.search(r"\bdk ", script) else ""
    body = f"echo {_OUT}\n{machine.PRELUDE}{docker}{{\n{script}\n}} </dev/null\n"
    r = await asyncio.wait_for(conn.run(f"{shell} -s", input=body, check=False), timeout=timeout)
    return SimpleNamespace(
        stdout=(r.stdout or "").split(f"{_OUT}\n", 1)[-1], stderr=r.stderr or "", exit_status=r.exit_status,
    )


async def as_root(conn, script: str, *, password: str = "", timeout: float):
    """Run ``script`` with bash as root: as this account if it is root, else through sudo, with
    ``password`` when sudo asks for one. The password goes to sudo on stdin and nowhere else.
    The script travels as base64, which no login shell can misread."""
    blob = base64.b64encode(script.encode()).decode()
    sudo = "sudo -k -S" if password else "sudo -n"
    r = await asyncio.wait_for(
        conn.run(
            f"bash -c 'S=$(echo {blob} | base64 -d); export LC_ALL=C; "
            f'if [ "$(id -u)" -eq 0 ]; then exec bash -c "$S"; fi; exec {sudo} bash -c "$S"\'',
            check=False, **({"input": f"{password}\n"} if password else {"stdin": asyncssh.DEVNULL}),
        ),
        timeout=timeout,
    )
    return SimpleNamespace(
        stdout=r.stdout or "", stderr=machine.without_prompt(r.stderr or ""), exit_status=r.exit_status,
    )
