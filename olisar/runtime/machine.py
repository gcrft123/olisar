"""What the app needs to know about a server before it uses it: where it is, whether Olisar can
run there, and what has to change first.

A cloud VM made for Olisar always looks the same: Ubuntu, port 22, sudo without a password. A
machine someone already owns doesn't, so this holds the parts that tell them apart: reading an
address (``parse_target``), explaining a connection that failed (``connect_error``), the shell
code that finds a way to run Docker (``PRELUDE``), and the check a deploy starts with
(``FACTS_SCRIPT``, ``assess``). Everything here is pure or is a script to run on the server; the
SSH side is :mod:`olisar.runtime.remote`.
"""

from __future__ import annotations

import asyncio
import errno
import ipaddress
import re
import shlex
import socket
import sys
import unicodedata
from dataclasses import dataclass
from typing import TYPE_CHECKING

from olisar.lazy import lazy

if TYPE_CHECKING:
    import asyncssh
else:
    asyncssh = lazy("asyncssh")

DEFAULT_USER = "ubuntu"  # what a cloud VM's account is called when nobody says
DEFAULT_PORT = 22

# ── where a server is ────────────────────────────────────────────────────────────

_NAME_RE = re.compile(r"^\w(?:[\w.-]*[\w.])?$")
_SCOPE_RE = re.compile(r"^[A-Za-z0-9._-]+$")
# Windows account names have spaces and any letters. Whatever this lets through is still quoted
# wherever it reaches a shell.
_USER_RE = re.compile(r"^\w[\w .@+'-]{0,63}\$?$")


@dataclass(frozen=True)
class Target:
    """A server, and the account the app signs in to it with."""

    host: str
    user: str = DEFAULT_USER
    port: int = DEFAULT_PORT

    @property
    def key(self) -> str:
        """Which server this is, the way OpenSSH's known_hosts names one: the bare host on port
        22 (so the keys pinned before a port could be set still match), else ``[host]:port``.
        Two ports on one address can be two machines behind a router."""
        host = self.host.lower()
        return host if self.port == DEFAULT_PORT else f"[{host}]:{self.port}"

    @property
    def private(self) -> bool:
        """Whether the address only works on the server's own network. Tailscale's addresses
        (100.64/10, ``*.ts.net``) aren't: they work wherever this computer is."""
        try:
            ip = ipaddress.ip_address(self.host)
        except ValueError:
            name = self.host.lower().rstrip(".")
            return name.endswith(".local") or "." not in name
        return any(ip.version == net.version and ip in net for net in _PRIVATE)


_PRIVATE = [ipaddress.ip_network(n) for n in (
    "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16", "127.0.0.0/8",
    "fe80::/10", "fc00::/7", "::1/128",
)]


def _is_ipv6(host: str) -> bool:
    address, _, scope = host.partition("%")
    try:
        ipaddress.IPv6Address(address)
    except ValueError:
        return False
    return bool(_SCOPE_RE.match(scope)) if "%" in host else True


def parse_target(host: object, user: object = "", port: object = None) -> Target:
    """The server an address, user and port name. The address can carry all three
    (``user@host:port``, ``ssh://user@host:port``, ``[v6]:port``), and a part typed there wins
    over a field left empty or at its default. Raises ``ValueError`` with a sentence for the
    operator, which never repeats what was typed: people do paste ``user:password@host``."""
    text = str(host or "").strip()
    if text.lower().startswith("ssh://"):
        text = text[6:].split("/", 1)[0]
    typed_user, _, address = text.rpartition("@")
    typed_port = ""
    if m := re.match(r"^\[([^\]]*)\](?::(.*))?$", address):
        address, typed_port = m.group(1), m.group(2) or ""
        valid = _is_ipv6(address)
    elif _is_ipv6(address):
        valid = True
    else:
        if address.count(":") == 1:
            address, typed_port = address.split(":")
        valid = bool(_NAME_RE.match(address))
    if not address:
        raise ValueError("Enter the server's address.")
    if not valid:
        raise ValueError("That isn't an address Olisar can use. Enter an IP address or a name like server.example.com.")

    name = str(user or "").strip()
    if typed_user and name in ("", DEFAULT_USER):
        name = typed_user
    # An accent typed as a character of its own is the same name.
    name = unicodedata.normalize("NFC", name) or DEFAULT_USER
    if not _USER_RE.match(name):
        raise ValueError("That isn't a user name Olisar can sign in with.")

    number = str(port if port is not None else "").strip()
    if typed_port and number in ("", str(DEFAULT_PORT)):
        number = typed_port
    number = number or str(DEFAULT_PORT)
    if not re.fullmatch(r"[0-9]{1,5}", number) or not 1 <= int(number) <= 65535:
        raise ValueError("The port has to be a number from 1 to 65535.")
    return Target(address, name, int(number))


# ── why a connection failed ──────────────────────────────────────────────────────


class ConnectFailed(RuntimeError):
    """The app couldn't get onto the server. The message is ready to show the operator."""

    def __init__(
        self, message: str, *, stage: str = "address", needs_password: bool = False, fix: str = "", platform: str = "",
    ) -> None:
        super().__init__(message)
        self.stage = stage
        self.needs_password = needs_password
        self.fix = fix
        self.platform = platform  # the system it runs, if it said


class HostKeyChanged(ConnectFailed):
    """A server presented a different SSH host key than the first time the app connected."""


def host_key_changed(server: Target, *, bot_on: str = "") -> HostKeyChanged:
    """``bot_on``: the address of the server this bot runs on, "" when that's this computer. Only
    a reset forgets the key, and one that runs elsewhere has to bring its data here first, or
    it would start on ``server`` without any."""
    if bot_on == server.key:
        rebuilt = "reset this bot under Settings → Bots, then set the server up again"
    else:
        first = "move this bot to this computer, then reset it" if bot_on else "reset this bot"
        rebuilt = f"{first} under Settings → Bots, set it up on this computer again, and move it to the server"
    elsewhere = (
        " This address only works on a local network, so you may just be on a different one, "
        "where another machine has it." if server.private else ""
    )
    return HostKeyChanged(
        f"{server.host} answered with a different SSH host key than the one Olisar saved the first "
        f"time it connected, so nothing was sent to it.{elsewhere} If you rebuilt or replaced the "
        f"server, {rebuilt}. If you didn't, "
        "something may be intercepting the connection."
    )


_NO_ROUTE = {errno.EHOSTUNREACH, errno.ENETUNREACH, errno.EHOSTDOWN, errno.ENETDOWN}


def _errnos(exc: BaseException) -> set[int]:
    """The error numbers behind a failed connect. A name with several addresses fails with one
    OSError that only quotes each attempt's."""
    if getattr(exc, "errno", None) is not None:
        return {exc.errno}
    return {int(n) for n in re.findall(r"\[(?:Errno|WinError) (\d+)\]", str(exc))}


def connect_error(exc: BaseException, server: Target, *, hosted: bool = False, platform: str = sys.platform) -> ConnectFailed:
    """Why the app couldn't open a connection to ``server``, in words. ``hosted``: this bot
    already runs there, so an unreachable server isn't necessarily a stopped bot."""
    if isinstance(exc, ConnectFailed):
        return exc
    numbers = _errnos(exc)
    lead = "Couldn't reach the server:"
    running = " The bot may still be running." if hosted else ""
    if isinstance(exc, socket.gaierror):
        nearby = f" It only works on the machine's own network.{running}" if server.private else ""
        return ConnectFailed(f"{lead} the name {server.host} wasn't found. Check the spelling, or use its IP address.{nearby}")
    if isinstance(exc, ConnectionRefusedError) or errno.ECONNREFUSED in numbers:
        return ConnectFailed(
            f"{lead} {server.host} refused the connection on port {server.port}. "
            "Check the port, and that SSH is turned on there."
        )
    timed_out = isinstance(exc, (asyncio.TimeoutError, TimeoutError)) or errno.ETIMEDOUT in numbers
    if timed_out or numbers & _NO_ROUTE:
        if server.private:
            # macOS reports the switch being off as "no route to host", nothing more.
            switch = (
                " If you are, check that Olisar is turned on in System Settings > Privacy & Security > Local Network."
                if platform == "darwin" and errno.EHOSTUNREACH in numbers else ""
            )
            return ConnectFailed(
                f"{lead} {server.host} only works on the machine's own network. Check that you're "
                f"on that network and the machine is on.{switch}{running}"
            )
        if timed_out:
            return ConnectFailed(
                f"{lead} {server.host} didn't answer on port {server.port}. Check the address, that "
                "the machine is on, and that its firewall lets SSH in."
            )
        return ConnectFailed(f"{lead} there's no route to {server.host}. Check this computer's internet connection.")
    if isinstance(exc, (asyncssh.ConnectionLost, asyncssh.ProtocolError, ConnectionError)):
        return ConnectFailed(
            f"{lead} {server.host} closed the connection on port {server.port} before signing in. "
            "Check that this is the port SSH uses."
        )
    return ConnectFailed(f"{lead} {exc or type(exc).__name__}")


# ── adding the app's key ─────────────────────────────────────────────────────────


def authorize_script(pubkey: str) -> str:
    """Add ``pubkey`` to the account's authorized_keys, once. For ``sh``, since this runs before
    anything is known about the machine. sshd ignores the file if anyone else can write to it."""
    key = shlex.quote(pubkey)
    return (
        "set -e; umask 077; mkdir -p ~/.ssh; f=~/.ssh/authorized_keys; touch \"$f\"; chmod go-w ~/.ssh \"$f\"\n"
        f"if ! grep -qxF {key} \"$f\"; then\n"
        "  if [ -s \"$f\" ] && [ -n \"$(tail -c 1 \"$f\")\" ]; then echo >> \"$f\"; fi\n"  # no final newline
        f"  printf '%s\\n' {key} >> \"$f\"\n"
        "fi\n"
        "if command -v restorecon >/dev/null 2>&1; then restorecon ~/.ssh \"$f\" >/dev/null 2>&1 || true; fi\n"
    )


def authorize_command(pubkey: str) -> str:
    """The same as one line, for the operator to run on the machine themselves."""
    return (
        "mkdir -p ~/.ssh && chmod 700 ~/.ssh && "
        f"{{ echo; echo {shlex.quote(pubkey)}; }} >> ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys"
    )


# ── shell code every remote command starts with ──────────────────────────────────

# A command run over SSH gets a shorter PATH than a login shell's.
_PATH = 'PATH="$PATH:/usr/local/bin:/usr/bin:/bin:/usr/local/sbin:/usr/sbin:/sbin:/snap/bin"; export PATH\n'

PRELUDE = _PATH + (
    'as_root() { if [ "$(id -u)" -eq 0 ]; then "$@"; else sudo -n "$@"; fi; }\n'
)

# ``dk`` is docker, by whichever way this account can run it: as itself (root, or in the docker
# group), else through sudo, as on a cloud VM. ``-n``: there's nobody at the other end to type a
# password, so sudo has to fail rather than wait for one.
DOCKER_PRELUDE = (
    'if [ "$(id -u)" -eq 0 ] || docker ps >/dev/null 2>&1; then dk() { docker "$@"; }\n'
    'else dk() { sudo -n docker "$@"; }; fi\n'
)

# ── the check ────────────────────────────────────────────────────────────────────

# For ``sh``: a machine without bash has to be able to say so. Reads only.
FACTS_SCRIPT = r"""LC_ALL=C; export LC_ALL
have() { command -v "$1" >/dev/null 2>&1; }
say() { printf '%s=%s\n' "$1" "$(printf '%s' "$2" | tr '\r\n' '  ')"; }
few() { if have timeout; then timeout 10 "$@"; else "$@"; fi; }
reach() {  # reach <docker command…>: ok, denied, or down (the daemon isn't answering)
  if out=$(few "$@" ps 2>&1 >/dev/null); then echo ok; return; fi
  case "$out" in
    *"ermission denied"*) echo denied ;;
    ''|*"onnect to the Docker"*|*"onnect to the docker"*|*"daemon running"*) echo down ;;
    *) echo denied ;;
  esac
}
echo __OLISAR_FACTS__
say kernel "$(uname -s)"
say arch "$(uname -m)"
say bits "$(getconf LONG_BIT 2>/dev/null)"
say os "$(. /etc/os-release 2>/dev/null; printf '%s' "$PRETTY_NAME")"
say distro "$(. /etc/os-release 2>/dev/null; printf '%s' "$ID")"
say like "$(. /etc/os-release 2>/dev/null; printf '%s' "$ID_LIKE")"
uid=$(id -u)
say uid "$uid"
say user "$(id -un)"
say groups "$(id -nG)"
have bash && say bash 1
have lsb_release && say lsb 1
[ -e /run/ostree-booted ] && say ostree 1
[ -d /run/systemd/system ] && say systemd 1
if have curl; then say fetch curl; elif have wget; then say fetch wget; fi
if [ "$uid" -eq 0 ]; then say root root
elif ! have sudo; then say root none
elif few sudo -n true >/dev/null 2>&1; then say root ok
else say root password; fi
D=docker; a=; b=
if have docker; then
  say docker "$(few docker --version 2>&1)"
  a=$(reach docker)
  if [ "$a" != ok ] && [ "$uid" -ne 0 ] && have sudo; then
    b=$(reach sudo -n docker)
    [ "$b" = denied ] || D="sudo -n docker"
  fi
  say direct "$a"
  say through_sudo "$b"
  say compose "$(few $D compose version --short 2>/dev/null)"
  if pidof dockerd >/dev/null 2>&1 || pgrep -x dockerd >/dev/null 2>&1; then say running 1; fi
fi
d=
if [ "$a" = ok ] || [ "$b" = ok ]; then d=$(few $D info --format '{{.DockerRootDir}}' 2>/dev/null); fi
[ -n "$d" ] || d=/var/lib/docker
while [ ! -e "$d" ] && [ "$d" != / ]; do d=$(dirname "$d"); done
set -- $(df -Pk "$d" 2>/dev/null | tail -n 1)
say free_kb "$4"
"""


@dataclass(frozen=True)
class Facts:
    kernel: str = ""
    arch: str = ""
    bits: str = ""
    os: str = ""
    distro: str = ""         # os-release's ID
    like: str = ""           # and ID_LIKE
    uid: str = ""
    user: str = ""
    groups: str = ""
    bash: str = ""
    lsb: str = ""
    ostree: str = ""         # an image-based system, which packages can't just be added to
    systemd: str = ""
    fetch: str = ""          # curl | wget | ""
    root: str = ""           # root | ok (sudo asks for nothing) | password | none (no sudo)
    docker: str = ""         # what `docker --version` prints
    direct: str = ""         # docker as this account: ok | denied | down
    through_sudo: str = ""   # and through sudo, when that didn't work
    compose: str = ""
    running: str = ""        # dockerd is up
    free_kb: str = ""
    # What sudo made of the password the operator gave: ok | wrong | denied | failed, or "" for
    # none given (or none needed). Filled in after the script, which never has the password.
    sudo_password: str = ""

    @property
    def usable(self) -> bool:
        """Whether this account can run Docker right now, one way or the other."""
        return "ok" in (self.direct, self.through_sudo)


def parse_facts(out: str) -> Facts | None:
    """What ``FACTS_SCRIPT`` printed, or None when it didn't run."""
    if "__OLISAR_FACTS__" not in (out or ""):
        return None
    found = dict(
        line.split("=", 1) for line in out.split("__OLISAR_FACTS__", 1)[1].splitlines() if "=" in line
    )
    known = Facts.__dataclass_fields__.keys() - {"sudo_password"}
    return Facts(**{k: v.strip() for k, v in found.items() if k in known})


# The image is 128 MB to download and 384 MB unpacked, and Docker keeps both: about half a GB a
# release. An update holds the old one and the new one, Docker itself takes about another half,
# and the rest is the bot's database and documents.
MIN_FREE_GB = 2
MIN_FREE_GB_INSTALLED = 1  # Docker and one release are already there

_ARCHES = {"x86_64": "x86-64", "amd64": "x86-64", "aarch64": "arm64", "arm64": "arm64"}

# What get.docker.com installs on (its own list), and the families it recognizes a fork of by
# asking lsb_release.
_SCRIPT_DISTROS = {
    "ubuntu", "debian", "raspbian", "centos", "fedora", "fedora-asahi-remix", "rhel", "rocky", "almalinux", "ol",
}

# A pinned release, so what's installed as root is a file whose checksum the app knows.
COMPOSE_VERSION = "v5.8.1"
_COMPOSE_DIR = "/usr/local/lib/docker/cli-plugins"
_COMPOSE_SHA = {
    "x86_64": "cf2713394ca63900da5d00e0be12045634cea93a504e1ab2f2ae24eed7f2d359",
    "aarch64": "e169103deb35aa6633a78eca0a2a0658275d573dd689a33c839c71badfa00cce",
}


def _compose_url(arch: str) -> str:
    return f"https://github.com/docker/compose/releases/download/{COMPOSE_VERSION}/docker-compose-linux-{arch}"


def _family(f: Facts) -> str:
    """Which package manager's instructions apply: apt, dnf, pacman, zypper, apk or ""."""
    ids = {f.distro, *f.like.split()}
    for family, names in (
        ("apt", {"debian", "ubuntu", "raspbian"}),
        ("dnf", {"fedora", "rhel", "centos", "amzn"}),
        ("pacman", {"arch"}),
        ("zypper", {"suse", "opensuse", "sles"}),
        ("apk", {"alpine"}),
    ):
        if ids & names:
            return "" if f.ostree else family
    return ""


def _script_supports(f: Facts) -> bool:
    if f.ostree:
        return False
    fork = bool({"debian", "ubuntu"} & set(f.like.split())) and bool(f.lsb) and f.distro != "kali"
    return f.distro in _SCRIPT_DISTROS or fork


_INSTALL = {
    "apt": "sudo apt-get update && sudo apt-get install -y",
    "dnf": "sudo dnf install -y",
    "pacman": "sudo pacman -S --needed",
    "zypper": "sudo zypper install -y",
    "apk": "sudo apk add",
}


def _install_by_hand(f: Facts) -> str:
    """Installing Docker on a system get.docker.com doesn't know, or "" where there isn't one
    right command."""
    family = _family(f)
    packages = {
        "apt": "docker.io", "dnf": "docker", "pacman": "docker docker-compose",
        "zypper": "docker docker-compose", "apk": "docker docker-cli-compose",
    }.get(family)
    if not packages:
        return ""
    start = "sudo rc-update add docker default && sudo service docker start" if family == "apk" else _start_command(f)
    parts = [f"{_INSTALL[family]} {packages}", start]
    if f.root == "password":
        parts.append(_group_command(f))
    return " && ".join(parts)


def _start_command(f: Facts) -> str:
    return "sudo systemctl enable --now docker" if f.systemd else "sudo service docker start"


def _group_command(f: Facts) -> str:
    return f"sudo groupadd -f docker && sudo usermod -aG docker {shlex.quote(f.user)}"


def fix_command(f: Facts, will: list[str]) -> str:
    """One line that does ``will`` when the operator runs it on the machine."""
    parts = []
    if "install_docker" in will:
        parts.append(
            "curl -fsSL https://get.docker.com | sudo sh" if f.fetch != "wget"
            else "wget -qO- https://get.docker.com | sudo sh"
        )
    if "install_compose" in will:
        url = _compose_url("aarch64" if _ARCHES.get(f.arch) == "arm64" else "x86_64")
        path = f"{_COMPOSE_DIR}/docker-compose"
        get = f"sudo curl -fsSL {url} -o {path}" if f.fetch != "wget" else f"sudo wget -qO {path} {url}"
        parts += [f"sudo mkdir -p {_COMPOSE_DIR}", get, f"sudo chmod 755 {path}"]
    if "start_docker" in will:
        parts.append(_start_command(f))
    if "docker_group" in will:
        parts.append(_group_command(f))
    return " && ".join(parts)


def _as_typed(f: Facts, command: str) -> str:
    """Without the sudos, on a machine that has none: there it's run as root."""
    return command.replace("sudo ", "") if f.root in ("none", "root") else command


def changes(f: Facts) -> list[str]:
    """What has to change on the machine before Docker works for this account."""
    will = []
    if not f.docker:
        will.append("install_docker")  # brings Compose, and starts it
    else:
        if not f.compose:
            will.append("install_compose")
        if not f.usable and not f.running:
            will.append("start_docker")
    # Only where sudo asks for a password: it's typed once, and everything after this (the
    # panel, updates) signs in with the key alone. Where sudo asks for nothing, sudo is used.
    if f.root in ("password", "none") and not f.usable and "docker" not in f.groups.split():
        will.append("docker_group")
    return will


def _joined(parts: list[str]) -> str:
    return parts[0] if len(parts) == 1 else f"{', '.join(parts[:-1])} and {parts[-1]}"


def machine_of(f: Facts) -> dict:
    version = re.search(r"\d+\.\d+[\w.]*", f.docker) if "podman" not in f.docker.lower() else None
    return {
        "platform": "linux" if f.kernel == "Linux" else "",
        "os": re.sub(r"\s*\([^)]*\)\s*$", "", f.os) or f.kernel,
        "arch": _ARCHES.get(f.arch, f.arch),
        "docker": version.group(0).rstrip(".") if version else "",
        "free_gb": int(_free_gb(f) or 0),
    }


def _free_gb(f: Facts) -> float | None:
    return int(f.free_kb) * 1024 / 1e9 if f.free_kb.isdigit() else None


def assess(f: Facts | None, *, bots: int = 0) -> dict:
    """Whether a deploy will work on the machine ``f`` describes: ``{ok, stage, error,
    needs_password, fix, machine, will, notes}``. Pure, because it's the whole difference between
    changing someone's machine and telling them why not. ``bots`` is how many Olisar installs
    are there already."""
    def stop(stage: str, error: str, *, needs_password: bool = False, fix: str = "", will: list[str] | None = None) -> dict:
        return {
            "ok": False, "stage": stage, "error": error, "needs_password": needs_password,
            "fix": _as_typed(f, fix) if f else fix, "machine": machine_of(f) if f else None, "will": will or [], "notes": [],
        }

    if f is None:
        return stop("system", "Olisar signed in, but couldn't run commands there. It needs an account with a normal shell.")
    if f.kernel != "Linux":
        return stop("system", f"Olisar runs on Linux, macOS and Windows, and this machine runs {f.kernel or 'something else'}.")
    # A 32-bit system on a 64-bit kernel is what 32-bit Raspberry Pi OS is.
    if f.arch not in _ARCHES or f.bits == "32":
        what = "a 32-bit system" if f.bits == "32" else f.arch or "something else"
        return stop("system", f"Olisar needs a 64-bit Intel, AMD or ARM system, and this machine runs {what}.")
    if not f.bash:
        family = _family(f)
        return stop(
            "system", "Olisar needs bash, which isn't installed on this machine. Install it, then check again.",
            fix=f"{_INSTALL[family]} bash" if family else "",
        )
    free, least = _free_gb(f), MIN_FREE_GB_INSTALLED if bots else MIN_FREE_GB
    if free is not None and free < least:
        return stop(
            "system",
            f"There's {free:.1f} GB free where this machine keeps Docker's data, and Olisar needs {least} GB. "
            "Free up some space, then check again.",
        )

    if "podman" in f.docker.lower():
        return stop(
            "docker",
            "The docker command on this machine is Podman, and Olisar needs Docker itself. Remove the "
            "podman-docker package, then check again.",
            fix={"apt": "sudo apt-get remove podman-docker", "dnf": "sudo dnf remove podman-docker",
                 "pacman": "sudo pacman -R podman-docker", "zypper": "sudo zypper remove podman-docker",
                 "apk": "sudo apk del podman-docker"}.get(_family(f), ""),
        )
    if not f.docker and not _script_supports(f):
        return stop(
            "docker",
            f"Olisar can't install Docker on {machine_of(f)['os']}. Install it yourself, then check again.",
            fix=_install_by_hand(f),
        )
    will = changes(f)
    if {"install_docker", "install_compose"} & set(will) and not f.fetch:
        family = _family(f)
        return stop(
            "docker", "Olisar needs curl or wget on this machine to download Docker. Install one, then check again.",
            fix=f"{_INSTALL[family]} curl" if family else "", will=will,
        )
    if will and f.root in ("password", "none") and f.sudo_password != "ok":
        task = _joined([
            {"install_docker": "install Docker", "install_compose": "install Docker Compose",
             "start_docker": "start Docker",
             "docker_group": f"let {f.user} use {'Docker' if len(will) == 1 else 'it'}"}[w] for w in will
        ])
        fix = fix_command(f, will)
        if f.root == "none":
            return stop("access", f"Olisar has to {task}, but this machine doesn't have sudo. Run this on it as root, or sign in as root.", fix=fix, will=will)
        if f.sudo_password == "wrong":
            return stop("access", f"Olisar has to {task}, and sudo on this machine didn't accept that password.", needs_password=True, fix=fix, will=will)
        if f.sudo_password:
            why = f"{f.user} isn't allowed to use sudo on this machine" if f.sudo_password == "denied" else "sudo didn't work on this machine"
            return stop("access", f"Olisar has to {task}, but {why}. Run this from an account that can, or sign in with one.", fix=fix, will=will)
        return stop("access", f"Olisar has to {task}, and sudo on this machine asks for a password.", needs_password=True, fix=fix, will=will)
    if f.docker and not f.usable and not will:
        return stop(
            "docker",
            f"Docker is on this machine but doesn't answer {f.user}. Get \"docker ps\" working for that account, "
            "then check again.",
        )
    return {
        "ok": True, "stage": "ready", "error": "", "needs_password": False, "fix": "",
        "machine": machine_of(f), "will": will, "notes": [],
    }


# ── the steps that need root ─────────────────────────────────────────────────────

ROOT_MARK = "__OLISAR_ROOT__"

_ROOT_HEAD = f"""exec </dev/null
echo {ROOT_MARK}
set -e
{_PATH}umask 022
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
fetch() {{ if command -v curl >/dev/null 2>&1; then curl -fsSL "$1" -o "$2"; else wget -qO "$2" "$1"; fi; }}
"""

_ROOT_DOCKER = """if ! command -v docker >/dev/null 2>&1; then
  fetch https://get.docker.com "$T/get-docker.sh"
  sh "$T/get-docker.sh"
fi
"""

_ROOT_COMPOSE = f"""if ! docker compose version >/dev/null 2>&1; then
  case "$(uname -m)" in
    x86_64|amd64) A=x86_64; S={_COMPOSE_SHA["x86_64"]} ;;
    *) A=aarch64; S={_COMPOSE_SHA["aarch64"]} ;;
  esac
  fetch "{_compose_url("$A")}" "$T/docker-compose"
  echo "$S  $T/docker-compose" | sha256sum -c - >/dev/null
  mkdir -p {_COMPOSE_DIR}
  cp "$T/docker-compose" {_COMPOSE_DIR}/docker-compose
  chmod 755 {_COMPOSE_DIR}/docker-compose
fi
"""

_ROOT_START = """if ! docker ps >/dev/null 2>&1; then
  if [ -d /run/systemd/system ]; then systemctl enable --now docker; else service docker start; fi
  n=0; until docker ps >/dev/null 2>&1 || [ $n -ge 20 ]; do n=$((n + 1)); sleep 1; done
  docker ps >/dev/null
fi
"""

# Docker installed as a snap makes no docker group, and a daemon that started without one keeps
# its socket for root. Docker gives the socket to the group itself from its next start; doing it
# here saves restarting it, which would stop every container on the machine. A socket that
# already has a group of its own is left as it is.
_ROOT_GROUP = """if ! getent group docker >/dev/null 2>&1; then
  if command -v groupadd >/dev/null 2>&1; then groupadd -rf docker; else addgroup -S docker; fi
fi
if [ "$(stat -Lc '%F %g' /var/run/docker.sock 2>/dev/null)" = "socket 0" ]; then
  chgrp docker /var/run/docker.sock
fi
"""


def root_script(will: list[str], user: str) -> str:
    """The steps in ``will``, for bash as root. Each looks before it acts, so a second run (or
    one after a failure partway) picks up where the first stopped. It reads nothing from stdin,
    where sudo was given the password."""
    script = _ROOT_HEAD
    if "install_docker" in will:
        script += _ROOT_DOCKER
    if {"install_docker", "install_compose"} & set(will):
        script += _ROOT_COMPOSE
    if {"install_docker", "start_docker"} & set(will):
        script += _ROOT_START
    if "docker_group" in will:
        who = shlex.quote(user)
        script += _ROOT_GROUP
        script += f"if command -v usermod >/dev/null 2>&1; then usermod -aG docker {who}; else addgroup {who} docker; fi\n"
    return script


def sudo_verdict(stdout: str, stderr: str) -> str:
    """What sudo did with a password: ok (the command ran), wrong, denied, or failed."""
    if ROOT_MARK in (stdout or ""):
        return "ok"
    said = (stderr or "").lower()
    if any(s in said for s in ("not in the sudoers", "not allowed to", "may not run sudo", "i'm afraid i can't do that")):
        return "denied"
    if any(s in said for s in ("try again", "incorrect", "password was provided", "password is required", "authentication fail")):
        return "wrong"
    return "failed"


def without_prompt(stderr: str) -> str:
    """sudo's stderr minus its password prompt (macOS's is just "Password:"). It's cut out here because sudo-rs has had
    releases without ``-p``, the option that would silence it."""
    return re.sub(r"(?m)^(?:\[sudo[^\]\n]*\][^:\n]*|Password): ?", "", stderr or "")
