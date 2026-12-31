"""Reading a server's address, saying why a connection failed, and deciding whether Olisar can
run on a machine.

Run:  uv run python -m unittest tests.test_machine -v

A cloud VM made for Olisar always looks the same; a machine someone owns can be anything, and
nothing on it may change until it's known what has to. So the decision is a pure function over
what one read-only script printed. The decisions are tested on made-up facts, and the scripts
are run for real, with ``docker`` and ``sudo`` faked on PATH.
"""

from __future__ import annotations

import asyncio
import errno
import os
import shlex
import shutil
import socket
import subprocess
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

import asyncssh

from olisar.runtime import machine
from olisar.runtime.machine import Facts, Target, assess, parse_target


class TargetTests(unittest.TestCase):
    def test_the_address_can_carry_the_user_and_port(self) -> None:
        for typed, want in {
            "192.168.1.20": ("192.168.1.20", "ubuntu", 22),
            " server.example.com ": ("server.example.com", "ubuntu", 22),
            "sam@box.local": ("box.local", "sam", 22),
            "sam@box:2222": ("box", "sam", 2222),
            "ssh://sam@box:2222": ("box", "sam", 2222),
            "ssh://sam@box/": ("box", "sam", 22),
            "[2001:db8::1]:2222": ("2001:db8::1", "ubuntu", 2222),
            "sam@[2001:db8::1]": ("2001:db8::1", "sam", 22),
            "2001:db8::1": ("2001:db8::1", "ubuntu", 22),
            "fe80::1%en0": ("fe80::1%en0", "ubuntu", 22),
        }.items():
            with self.subTest(typed):
                got = parse_target(typed)
                self.assertEqual((got.host, got.user, got.port), want)

    def test_a_windows_account_can_have_spaces_and_accents(self) -> None:
        for name in ("John Smith", "Olí", "O'Brien"):
            self.assertEqual(parse_target("box", name).user, name)
        self.assertEqual(parse_target("John Smith@box").user, "John Smith")
        self.assertEqual(parse_target("box", "Oli\u0301").user, "Olí")

    def test_a_field_someone_filled_in_wins_over_the_address(self) -> None:
        self.assertEqual(parse_target("sam@box:2222", "ubuntu", 22), Target("box", "sam", 2222))
        self.assertEqual(parse_target("sam@box:2222", "", None), Target("box", "sam", 2222))
        self.assertEqual(parse_target("sam@box:2222", "kim", "2200"), Target("box", "kim", 2200))

    def test_what_cant_be_an_address_is_refused_without_repeating_it(self) -> None:
        for host, user, port in (
            ("", "", None), ("box; rm -rf /", "", None), ("-oProxyCommand=x", "", None), ("$(id)", "", None),
            ("box:22:22", "", None), ("[box]:22", "", None), ("fe80::1%$(id)", "", None), ("a b", "", None),
            ("box", "-l", None), ("box", "$(id)", None), ("box", "a\nb", None), ("box", "a\x1bb", None), ("box", "a\tb", None),
            ("box", "", 0), ("box", "", 65536), ("box", "", "ssh"), ("box:ssh", "", None), ("box", "", "²"),
        ):
            with self.subTest(host=host, user=user, port=port), self.assertRaises(ValueError):
                parse_target(host, user, port)
        with self.assertRaises(ValueError) as refused:
            parse_target("sam:hunter2@box")
        self.assertNotIn("hunter2", str(refused.exception))

    def test_a_server_is_named_as_known_hosts_names_it(self) -> None:
        self.assertEqual(Target("Box.Example.com").key, "box.example.com")
        self.assertEqual(Target("box", port=2222).key, "[box]:2222")
        self.assertEqual(Target("2001:db8::1", port=2222).key, "[2001:db8::1]:2222")

    def test_which_addresses_only_work_nearby(self) -> None:
        for host in ("10.0.0.4", "172.16.3.1", "192.168.1.20", "169.254.1.1", "fe80::1%en0", "fd00::5", "box", "box.local"):
            self.assertTrue(Target(host).private, host)
        # Tailscale's work from anywhere, and so do these.
        for host in ("100.101.102.103", "box.tail1234.ts.net", "8.8.8.8", "172.32.0.1", "2001:4860::1", "example.com"):
            self.assertFalse(Target(host).private, host)


class ConnectErrorTests(unittest.TestCase):
    HOME, CLOUD = Target("192.168.1.20", "sam"), Target("203.0.113.5", "ubuntu", 2222)

    def say(self, exc, server, **kw) -> str:
        return str(machine.connect_error(exc, server, **{"platform": "linux", **kw}))

    def test_each_cause_gets_its_own_sentence(self) -> None:
        self.assertIn("refused the connection on port 2222", self.say(ConnectionRefusedError(errno.ECONNREFUSED, "x"), self.CLOUD))
        self.assertIn("wasn't found", self.say(socket.gaierror(8, "nodename nor servname"), Target("nope.example.com")))
        self.assertIn("didn't answer on port 2222", self.say(asyncio.TimeoutError(), self.CLOUD))
        self.assertIn("closed the connection", self.say(asyncssh.ConnectionLost("x"), self.CLOUD))
        # A name with several addresses fails with one error that only quotes the others.
        several = OSError("Multiple exceptions: [Errno 61] Connect call failed, [Errno 61] Connect call failed")
        if errno.ECONNREFUSED == 61:
            self.assertIn("refused the connection", self.say(several, self.CLOUD))

    def test_an_address_at_home_says_so(self) -> None:
        said = self.say(asyncio.TimeoutError(), self.HOME)
        self.assertIn("only works on the machine's own network", said)
        self.assertNotIn("may still be running", said)
        self.assertIn("The bot may still be running.", self.say(asyncio.TimeoutError(), self.HOME, hosted=True))
        self.assertNotIn("network", self.say(asyncio.TimeoutError(), self.CLOUD))

    def test_macos_may_be_the_one_blocking_it(self) -> None:
        blocked = OSError(errno.EHOSTUNREACH, "No route to host")
        self.assertIn("Local Network", self.say(blocked, self.HOME, platform="darwin"))
        self.assertNotIn("Local Network", self.say(blocked, self.HOME))
        self.assertNotIn("Local Network", self.say(blocked, self.CLOUD, platform="darwin"))
        self.assertNotIn("Local Network", self.say(asyncio.TimeoutError(), self.HOME, platform="darwin"))

    def test_a_changed_host_key_at_home_may_be_another_network(self) -> None:
        self.assertIn("local network", str(machine.host_key_changed(self.HOME)))
        self.assertNotIn("local network", str(machine.host_key_changed(self.CLOUD)))
        for bot_on, advice in (
            (self.CLOUD.key, "server, reset this bot under Settings → Bots, then set the server up again."),
            ("", "server, reset this bot under Settings → Bots, set it up on this computer again, and move it to the server."),
            (self.HOME.key, "server, move this bot to this computer, then reset it under Settings → Bots, set it up on this computer again,"),
        ):
            self.assertIn(advice, str(machine.host_key_changed(self.CLOUD, bot_on=bot_on)))


# A cloud VM as Oracle hands it over, and a home server that's been running Docker for years.
FRESH = Facts(
    kernel="Linux", arch="aarch64", bits="64", os="Ubuntu 24.04.1 LTS", distro="ubuntu", like="debian",
    uid="1001", user="ubuntu", groups="ubuntu sudo", bash="1", lsb="1", systemd="1", fetch="curl", root="ok",
    free_kb=str(40 * 10**6),
)
HOME = replace(
    FRESH, arch="x86_64", os="Debian GNU/Linux 13 (trixie)", distro="debian", like="", user="sam",
    groups="sam sudo docker", root="password", docker="Docker version 27.3.1, build ce12230", direct="ok",
    compose="2.29.7", running="1",
)
# Docker's there, but only root can use it.
NOT_IN_GROUP = replace(HOME, groups="sam sudo", direct="denied", through_sudo="denied")
NO_DOCKER = replace(HOME, groups="sam sudo", docker="", direct="", compose="", running="")


class AssessTests(unittest.TestCase):
    def ready(self, facts: Facts, will: list[str], **kw) -> None:
        got = assess(facts, **kw)
        self.assertTrue(got["ok"], got)
        self.assertEqual((got["stage"], got["error"], got["fix"], got["needs_password"]), ("ready", "", "", False))
        self.assertEqual(got["will"], will)

    def stopped(self, facts: Facts | None, stage: str, *said: str, needs_password: bool = False, **kw) -> dict:
        got = assess(facts, **kw)
        self.assertFalse(got["ok"], got)
        self.assertEqual((got["stage"], got["needs_password"]), (stage, needs_password), got)
        for words in said:
            self.assertIn(words, got["error"])
        return got

    def test_a_machine_with_docker_working_needs_nothing(self) -> None:
        self.ready(HOME, [])
        self.assertEqual(
            assess(HOME)["machine"],
            {"platform": "linux", "os": "Debian GNU/Linux 13", "arch": "x86-64", "docker": "27.3.1", "free_gb": 40},
        )
        self.ready(replace(HOME, user="root", uid="0", root="root", groups="root"), [])

    def test_a_cloud_vm_gets_docker_and_its_groups_are_left_alone(self) -> None:
        self.ready(FRESH, ["install_docker"])
        deployed = replace(FRESH, docker="Docker version 28.1.1", direct="denied", through_sudo="ok", compose="2.35", running="1")
        self.ready(deployed, [])
        self.ready(replace(deployed, compose=""), ["install_compose"])

    def test_not_a_machine_the_image_runs_on(self) -> None:
        self.stopped(replace(FRESH, kernel="FreeBSD"), "system", "Linux, macOS and Windows", "FreeBSD")
        self.stopped(replace(FRESH, arch="armv7l", bits="32"), "system", "64-bit", "32-bit")
        self.stopped(replace(FRESH, bits="32"), "system", "32-bit")  # a 32-bit system on a 64-bit kernel
        self.stopped(replace(FRESH, arch="riscv64"), "system", "riscv64")
        self.stopped(None, "system", "couldn't run commands")
        got = self.stopped(replace(FRESH, bash="", distro="alpine", like=""), "system", "bash")
        self.assertEqual(got["fix"], "sudo apk add bash")

    def test_too_little_space(self) -> None:
        self.stopped(replace(HOME, free_kb="1400000"), "system", "1.4 GB free", "2 GB")
        self.ready(replace(HOME, free_kb="1400000"), [], bots=1)  # Docker and an image are there already
        self.stopped(replace(HOME, free_kb="400000"), "system", "0.4 GB free", "1 GB", bots=1)
        self.ready(replace(HOME, free_kb=""), [])  # df said nothing; not a reason to refuse

    def test_podman_answering_as_docker(self) -> None:
        got = self.stopped(replace(HOME, distro="fedora", docker="podman version 5.2.3"), "docker", "Podman")
        self.assertEqual(got["fix"], "sudo dnf remove podman-docker")
        self.assertEqual(got["machine"]["docker"], "")

    def test_docker_this_account_cant_use(self) -> None:
        got = self.stopped(NOT_IN_GROUP, "access", "let sam use Docker", "asks for a password", needs_password=True)
        self.assertEqual(got["will"], ["docker_group"])
        self.assertEqual(got["fix"], "sudo groupadd -f docker && sudo usermod -aG docker sam")
        self.ready(replace(NOT_IN_GROUP, sudo_password="ok"), ["docker_group"])
        self.stopped(replace(NOT_IN_GROUP, sudo_password="wrong"), "access", "didn't accept that password", needs_password=True)
        self.stopped(replace(NOT_IN_GROUP, sudo_password="denied"), "access", "sam isn't allowed to use sudo")
        self.stopped(replace(NOT_IN_GROUP, sudo_password="failed"), "access", "sudo didn't work")

    def test_no_sudo_at_all(self) -> None:
        got = self.stopped(replace(NOT_IN_GROUP, root="none"), "access", "doesn't have sudo")
        self.assertEqual(got["fix"], "groupadd -f docker && usermod -aG docker sam")

    def test_docker_missing(self) -> None:
        got = self.stopped(NO_DOCKER, "access", "install Docker", needs_password=True)
        self.assertEqual(got["will"], ["install_docker", "docker_group"])
        self.assertEqual(
            got["fix"],
            "curl -fsSL https://get.docker.com | sudo sh && sudo groupadd -f docker && sudo usermod -aG docker sam",
        )
        self.ready(replace(NO_DOCKER, sudo_password="ok"), ["install_docker", "docker_group"])
        self.ready(replace(NO_DOCKER, user="root", root="root"), ["install_docker"])
        wget = assess(replace(NO_DOCKER, fetch="wget"))
        self.assertTrue(wget["fix"].startswith("wget -qO- https://get.docker.com | sudo sh"))
        got = self.stopped(replace(NO_DOCKER, fetch=""), "docker", "curl or wget")
        self.assertIn("install -y curl", got["fix"])

    def test_docker_stopped(self) -> None:
        got = self.stopped(replace(HOME, direct="down", running=""), "access", "start Docker", needs_password=True)
        self.assertEqual((got["will"], got["fix"]), (["start_docker"], "sudo systemctl enable --now docker"))
        self.ready(replace(FRESH, docker="Docker version 28", direct="down", through_sudo="down", compose="2"), ["start_docker"])

    def test_compose_missing(self) -> None:
        got = self.stopped(replace(HOME, compose=""), "access", "Docker Compose", needs_password=True)
        self.assertEqual(got["will"], ["install_compose"])
        self.assertIn(f"/{machine.COMPOSE_VERSION}/docker-compose-linux-x86_64", got["fix"])

    def test_in_the_group_and_still_not_answered(self) -> None:
        self.stopped(replace(HOME, direct="denied", through_sudo="denied"), "docker", "docker ps")

    def test_a_distro_dockers_script_doesnt_know(self) -> None:
        arch = replace(NO_DOCKER, distro="arch", like="", os="Arch Linux")
        got = self.stopped(arch, "docker", "can't install Docker on Arch Linux")
        self.assertIn("pacman -S --needed docker docker-compose", got["fix"])
        self.assertIn("usermod -aG docker sam", got["fix"])
        self.ready(replace(HOME, distro="arch", like=""), [])  # with Docker there, the distro doesn't matter
        self.assertEqual(self.stopped(replace(NO_DOCKER, distro="nixos", like=""), "docker")["fix"], "")
        # A fork the script recognizes by asking lsb_release, and the same one without it.
        mint = replace(FRESH, distro="linuxmint", like="ubuntu debian")
        self.ready(mint, ["install_docker"])
        self.stopped(replace(mint, lsb=""), "docker")

    def test_every_fix_is_one_line_a_shell_can_read(self) -> None:
        for facts in (FRESH, NO_DOCKER, NOT_IN_GROUP, replace(HOME, compose=""), replace(HOME, direct="down", running="")):
            for will in (["install_docker", "docker_group"], ["install_compose", "start_docker"]):
                fix = machine.fix_command(facts, will)
                self.assertNotIn("\n", fix)
                self.assertEqual(subprocess.run(["sh", "-n", "-c", fix], capture_output=True).returncode, 0, fix)


SUDO = r"""#!/bin/sh
# Asks for a password, unless nopasswd is there. Runs the command where the docker stub can tell.
echo "sudo $*" >> "$STUB/calls"
stdin=
while :; do case "$1" in -n) no=1 ;; -k) ;; -S) stdin=1 ;; *) break ;; esac; shift; done
if [ -f "$STUB/denied" ]; then echo "$USER is not in the sudoers file." >&2; exit 1; fi
if ! [ -f "$STUB/nopasswd" ]; then
  [ -n "$stdin" ] || { echo "sudo: a password is required" >&2; exit 1; }
  printf '[sudo] password for sam: ' >&2
  IFS= read -r given
  [ "$given" = "$(cat "$STUB/password")" ] || { echo "Sorry, try again." >&2; echo "sudo: 1 incorrect password attempt" >&2; exit 1; }
fi
AS_ROOT=1 exec "$@"
"""

DOCKER = r"""#!/bin/sh
echo "${AS_ROOT:+root }docker $*" >> "$STUB/calls"
case "$1" in
  --version) echo "Docker version 27.3.1, build ce12230"; exit 0 ;;
  compose) [ -f "$STUB/no-compose" ] && exit 1; echo 2.29.7; exit 0 ;;
esac
if [ -f "$STUB/down" ]; then
  echo "Cannot connect to the Docker daemon at unix:///var/run/docker.sock. Is the docker daemon running?" >&2; exit 1
fi
if [ -z "$AS_ROOT" ] && ! [ -f "$STUB/in-group" ]; then
  echo "permission denied while trying to connect to the Docker daemon socket" >&2; exit 1
fi
echo ok
"""

# What the step that lets an account use Docker asks and does. The machine has a docker group and
# a Docker socket that's the group's, unless no-group or root-socket is there.
ACCOUNT_TOOLS = {
    "getent": '#!/bin/sh\n[ "$*" = "group docker" ] && ! [ -f "$STUB/no-group" ]\n',
    "groupadd": '#!/bin/sh\necho "groupadd $*" >> "$STUB/calls"\nrm -f "$STUB/no-group"\n',
    "usermod": '#!/bin/sh\necho "usermod $*" >> "$STUB/calls"\n'
               '[ -f "$STUB/no-group" ] || exit 0\necho "usermod: group \'docker\' does not exist" >&2\nexit 6\n',
    "stat": '#!/bin/sh\nif [ -f "$STUB/root-socket" ]; then echo "socket 0"; else echo "socket 996"; fi\n',
    "chgrp": '#!/bin/sh\necho "chgrp $*" >> "$STUB/calls"\n',
}


class ScriptTests(unittest.TestCase):
    """The shell code, run by a real shell."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.home = self.root / "home"
        self.home.mkdir()
        self.stub = self.root / "stub"
        self.stub.mkdir()
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.fake("sudo", SUDO)
        self.fake("docker", DOCKER)
        for name, body in ACCOUNT_TOOLS.items():
            self.fake(name, body)
        (self.stub / "password").write_text("hunter2\n")

    def fake(self, name: str, body: str) -> None:
        (self.bin / name).write_text(body)
        (self.bin / name).chmod(0o755)

    def flag(self, *names: str) -> None:
        for name in names:
            (self.stub / name).touch()

    def sh(self, script: str, *, shell: str = "bash", given: str | None = None) -> subprocess.CompletedProcess:
        env = {"HOME": str(self.home), "USER": "sam", "PATH": f"{self.bin}:/usr/bin:/bin:/usr/sbin:/sbin", "STUB": str(self.stub)}
        return subprocess.run([shell, "-s"] if given is None else [shell, "-c", script],
                              input=script if given is None else given, env=env, capture_output=True, text=True, timeout=30)

    def facts(self) -> Facts:
        got = machine.parse_facts(self.sh(machine.PRELUDE + machine.FACTS_SCRIPT, shell="sh").stdout)
        self.assertIsNotNone(got)
        return got

    def calls(self) -> str:
        path = self.stub / "calls"
        return path.read_text() if path.exists() else ""

    def test_the_facts_a_machine_gives(self) -> None:
        got = self.facts()
        self.assertEqual((got.kernel, got.uid), (os.uname().sysname, str(os.getuid())))
        self.assertEqual((got.bash, got.docker), ("1", "Docker version 27.3.1, build ce12230"))
        self.assertEqual((got.root, got.direct, got.through_sudo), ("password", "denied", "denied"))
        self.assertTrue(got.free_kb.isdigit())
        self.assertFalse(got.usable)

        self.flag("nopasswd")
        got = self.facts()
        self.assertEqual((got.root, got.direct, got.through_sudo, got.compose), ("ok", "denied", "ok", "2.29.7"))
        self.assertTrue(got.usable)

        self.flag("in-group", "no-compose")
        got = self.facts()
        self.assertEqual((got.direct, got.through_sudo, got.compose), ("ok", "", ""))

        self.flag("down")
        self.assertEqual((self.facts().direct, self.facts().through_sudo), ("down", "down"))

    def test_looking_never_asks_sudo_for_more_than_an_answer(self) -> None:
        self.facts()
        for call in self.calls().splitlines():
            if call.startswith("sudo"):
                self.assertIn(call, ("sudo -n true", "sudo -n docker ps"))

    def test_docker_goes_through_sudo_only_when_it_has_to(self) -> None:
        run = machine.PRELUDE + machine.DOCKER_PRELUDE + "dk run 'a b'\n"
        self.flag("nopasswd")
        self.sh(run)
        self.assertIn("root docker run a b", self.calls())
        (self.stub / "calls").unlink()
        self.flag("in-group")
        self.sh(run)
        self.assertNotIn("sudo", self.calls())

    def test_sudo_that_wants_a_password_fails_instead_of_waiting(self) -> None:
        got = self.sh(machine.PRELUDE + machine.DOCKER_PRELUDE + "dk ps\n")
        self.assertNotEqual(got.returncode, 0)
        self.assertIn("a password is required", got.stderr)

    def test_what_sudo_made_of_a_password(self) -> None:
        verdict = lambda r: machine.sudo_verdict(r.stdout, machine.without_prompt(r.stderr))  # noqa: E731
        ask = f"sudo -k -S echo {machine.ROOT_MARK}"
        self.assertEqual(verdict(self.sh(ask, given="hunter2\n")), "ok")
        wrong = self.sh(ask, given="nope\n")
        self.assertEqual(verdict(wrong), "wrong")
        self.assertEqual(machine.without_prompt(wrong.stderr).splitlines()[0], "Sorry, try again.")
        self.flag("denied")
        self.assertEqual(verdict(self.sh(ask, given="hunter2\n")), "denied")
        self.assertEqual(machine.sudo_verdict("", "sudo: something else"), "failed")

    def test_root_steps_only_do_what_is_missing(self) -> None:
        for name in ("systemctl", "service", "curl"):
            self.fake(name, f'#!/bin/sh\necho "{name} $*" >> "$STUB/calls"\n')
        self.flag("in-group")
        got = self.sh(machine.root_script(["install_docker", "docker_group"], "sam"), given="")
        self.assertEqual(got.returncode, 0, got.stderr)
        self.assertIn(machine.ROOT_MARK, got.stdout)
        self.assertIn("usermod -aG docker sam", self.calls())
        for untouched in ("curl", "systemctl", "service", "groupadd", "chgrp"):
            self.assertNotIn(untouched, self.calls())

    def test_a_machine_with_no_docker_group_gets_one(self) -> None:
        """Docker installed as a snap makes no docker group, and a daemon that started without
        one keeps its socket for root. Nothing is restarted, which would stop the machine's
        other containers."""
        self.flag("no-group", "root-socket")
        got = self.sh(machine.root_script(["docker_group"], "sam"), given="")
        self.assertEqual(got.returncode, 0, got.stderr)
        handed_over = ["chgrp docker /var/run/docker.sock", "usermod -aG docker sam"]
        self.assertEqual(self.calls().splitlines(), ["groupadd -rf docker", *handed_over])
        # A group someone added by hand since Docker started: the socket is still root's.
        self.assertEqual(self.sh(machine.root_script(["docker_group"], "sam"), given="").returncode, 0)
        self.assertEqual(self.calls().splitlines()[3:], handed_over)

    @unittest.skipIf(shutil.which("docker", path="/usr/local/bin:/usr/bin:/bin:/usr/local/sbin:/usr/sbin:/sbin:/snap/bin"),
                     "docker is installed here")
    def test_docker_comes_from_dockers_own_script(self) -> None:
        shutil.move(self.bin / "docker", self.stub / "docker")
        self.fake("curl", '#!/bin/sh\necho "curl $*" >> "$STUB/calls"\n'
                          f'echo \'cp "$STUB/docker" {shlex.quote(str(self.bin))}/docker\' > "$4"\n')
        self.flag("in-group")
        got = self.sh(machine.root_script(["install_docker"], "sam"), given="")
        self.assertEqual(got.returncode, 0, got.stderr)
        self.assertIn("curl -fsSL https://get.docker.com -o", self.calls())
        self.assertTrue((self.bin / "docker").exists())

    def test_a_compose_download_with_the_wrong_checksum_isnt_installed(self) -> None:
        self.fake("curl", '#!/bin/sh\necho junk > "$4"\n')
        for name in ("mkdir", "cp", "chmod"):  # so that a failure here can't touch this computer
            self.fake(name, f'#!/bin/sh\necho "{name} $*" >> "$STUB/calls"\n')
        self.flag("no-compose", "in-group")
        got = self.sh(machine.root_script(["install_compose"], "sam"), given="")
        self.assertNotEqual(got.returncode, 0)
        self.assertNotIn("cp ", self.calls())

    def test_adding_the_key(self) -> None:
        ssh = self.home / ".ssh"
        ssh.mkdir()
        keys = ssh / "authorized_keys"
        keys.write_text("ssh-ed25519 AAAAtheirs sam@laptop")  # no final newline
        keys.chmod(0o666)
        for _ in range(2):
            got = self.sh(machine.authorize_script("ssh-ed25519 AAAAours olisar-app"), shell="sh")
            self.assertEqual(got.returncode, 0, got.stderr)
        self.assertEqual(keys.read_text().splitlines(), ["ssh-ed25519 AAAAtheirs sam@laptop", "ssh-ed25519 AAAAours olisar-app"])
        self.assertEqual(keys.stat().st_mode & 0o022, 0)

        shutil.rmtree(ssh)
        for shell in ("sh", "bash"):
            self.assertEqual(self.sh(machine.authorize_command("ssh-ed25519 AAAAours olisar-app") + "\n", shell=shell).returncode, 0)
        self.assertIn("ssh-ed25519 AAAAours olisar-app\n", keys.read_text())
        self.assertEqual((ssh.stat().st_mode & 0o777, keys.stat().st_mode & 0o777), (0o700, 0o600))


if __name__ == "__main__":
    unittest.main()
