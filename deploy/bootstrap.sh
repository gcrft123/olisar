#!/usr/bin/env bash
#
# Olisar server bootstrap — run on a Linux machine (a home server, or a fresh cloud VM such
# as an Oracle Cloud Free Tier Ubuntu ARM instance) to install Docker and bring up the bot's
# backend 24/7, reachable over Tailscale Funnel at an https://…ts.net URL (no domain, no
# open ports).
#
#   curl -fsSL https://raw.githubusercontent.com/gcrft123/olisar/main/deploy/bootstrap.sh | bash
#
# Reads answers interactively, or from matching env vars if already set (for scripting).
set -euo pipefail

REPO_RAW="https://raw.githubusercontent.com/gcrft123/olisar/main/deploy"
DIR="${OLISAR_DIR:-$HOME/olisar}"
PATH="$PATH:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin:/snap/bin"; export PATH
# With no terminal to ask on, sudo has to fail rather than wait for a password.
SUDO=""
if [ "$(id -u)" -ne 0 ]; then
  SUDO="sudo"; { : >/dev/tty; } 2>/dev/null || SUDO="sudo -n"
fi

say() { printf '\n\033[1;36m==>\033[0m %s\n' "$*"; }
ask() { # ask VAR "Prompt" — keep existing env value if set
  local var="$1" prompt="$2" cur="${!1:-}"
  if [ -n "$cur" ]; then printf '%s: (using value already set)\n' "$prompt"; return; fi
  printf '%s: ' "$prompt"; read -r "$var" </dev/tty
}
stop() { echo "$*" >&2; exit 1; }

[ "$(uname -s)" = Linux ] || stop "Olisar's server runs on Linux, and this is $(uname -s)."

# $DIR may already be something else, such as a clone of this repo with a .env of its own. An
# install has the desktop app's mark, a compose file for our image, or (when an earlier run
# stopped partway) nothing but files this script and the app put there. The desktop app decides
# the same way (olisar/runtime/remote.py).
OWN='\.env|\.olisar-owner|olisar-update\.(sh|timer|service)|last-update\.json|versions\.json|export|import'
if [ -e "$DIR" ] && ! [ -s "$DIR/.olisar-owner" ] \
  && ! grep -qs 'ghcr.io/gcrft123/olisar' "$DIR/docker-compose.yml" \
  && { ! [ -d "$DIR" ] || [ -n "$(ls -A "$DIR" | grep -vxE "$OWN")" ]; }; then
  stop "$DIR already exists and isn't an Olisar install. Choose another folder with OLISAR_DIR, such as OLISAR_DIR=$HOME/olisar-bot."
fi

say "Installing Docker (if needed)…"
if ! command -v docker >/dev/null 2>&1; then
  curl -fsSL https://get.docker.com | $SUDO sh
  $SUDO usermod -aG docker "$(id -un)" || true
fi
case "$(docker --version 2>/dev/null)" in
  *[Pp]odman*) stop "The docker command here is Podman, and Olisar needs Docker itself. Remove the podman-docker package and run this again." ;;
esac
# As this account when it can use Docker already, else through sudo.
DK="docker"; docker ps >/dev/null 2>&1 || DK="$SUDO docker"
if ! $DK ps >/dev/null 2>&1; then
  say "Starting Docker…"
  if [ -d /run/systemd/system ]; then $SUDO systemctl enable --now docker; else $SUDO service docker start; fi
  for _ in $(seq 1 20); do $DK ps >/dev/null 2>&1 && break; sleep 1; done
  $DK ps >/dev/null || stop "Docker isn't running."
fi
if ! $DK compose version >/dev/null 2>&1; then
  say "Installing Docker Compose…"
  # The release and checksums the desktop app installs (olisar/runtime/machine.py).
  case "$(uname -m)" in
    x86_64|amd64)  ARCH=x86_64;  SHA=cf2713394ca63900da5d00e0be12045634cea93a504e1ab2f2ae24eed7f2d359 ;;
    aarch64|arm64) ARCH=aarch64; SHA=e169103deb35aa6633a78eca0a2a0658275d573dd689a33c839c71badfa00cce ;;
    *) stop "Olisar needs a 64-bit Intel, AMD or ARM machine." ;;
  esac
  TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
  curl -fsSL "https://github.com/docker/compose/releases/download/v5.8.1/docker-compose-linux-$ARCH" -o "$TMP/docker-compose"
  echo "$SHA  $TMP/docker-compose" | sha256sum -c - >/dev/null || stop "The Docker Compose download was damaged. Run this again."
  $SUDO mkdir -p /usr/local/lib/docker/cli-plugins
  $SUDO install -m 0755 "$TMP/docker-compose" /usr/local/lib/docker/cli-plugins/docker-compose
fi
DC="$DK compose"

mkdir -p "$DIR"; cd "$DIR"
say "Fetching the updater…"
# The updater owns the compose file: it resolves the newest stable release, pins that image by
# digest, applies it health-gated, and rolls back if it doesn't come up. Installing it here
# means a hand-bootstrapped server behaves exactly like one the desktop app deployed.
curl -fsSL "$REPO_RAW/olisar-update.sh" -o olisar-update.sh
chmod +x olisar-update.sh

# Earlier builds ran this updater on a daily systemd timer. The desktop app now applies
# updates itself (whenever it comes up on a newer build than the server), so retire the timer
# rather than leaving a second, invisible updater armed on a re-bootstrapped one.
if [ -e /etc/systemd/system/olisar-update.timer ] || [ -e /etc/systemd/system/olisar-update.service ]; then
  $SUDO systemctl disable --now olisar-update.timer >/dev/null 2>&1 || true
  $SUDO rm -f /etc/systemd/system/olisar-update.timer /etc/systemd/system/olisar-update.service
  $SUDO systemctl daemon-reload || true
fi
rm -f olisar-update.timer olisar-update.service

if [ ! -f .env ]; then
  say "Let's configure Olisar. (From the Discord Developer Portal + your API keys.)"
  ask DISCORD_TOKEN          "Discord bot token"
  ask DISCORD_CLIENT_ID      "Discord client ID"
  ask DISCORD_CLIENT_SECRET  "Discord client secret"
  ask ADMIN_ALLOWLIST        "Your Discord user ID (so you can sign in)"
  ask GEMINI_API_KEY         "Gemini API key (free — aistudio.google.com/apikey)"
  ask TAILSCALE_AUTH         "Tailscale auth key (login.tailscale.com/admin/settings/keys)"
  TARGET_GUILD_ID="${TARGET_GUILD_ID:-}"
  (umask 077; cat > .env) <<EOF
DISCORD_TOKEN=${DISCORD_TOKEN}
DISCORD_CLIENT_ID=${DISCORD_CLIENT_ID}
DISCORD_CLIENT_SECRET=${DISCORD_CLIENT_SECRET}
ADMIN_ALLOWLIST=${ADMIN_ALLOWLIST}
TARGET_GUILD_ID=${TARGET_GUILD_ID}
GEMINI_API_KEY=${GEMINI_API_KEY}
TAILSCALE_AUTH=${TAILSCALE_AUTH}
OLISAR_FUNNEL_HOSTNAME=${OLISAR_FUNNEL_HOSTNAME:-olisar}
OLISAR_HEADLESS=1
EOF
  chmod 600 .env
else
  say ".env already exists — reusing it."
fi

say "Pulling the latest Olisar release and starting it…"
./olisar-update.sh --start || { echo "Update/start failed — see the output above."; exit 1; }

say "Waiting for the public URL (this can take up to ~2 minutes on first run)…"
URL=""
for _ in $(seq 1 60); do
  # The backend publishes its public URL in state.json; fall back to the log marker.
  CID="$($DC ps -q 2>/dev/null | head -1)"
  if [ -n "$CID" ]; then
    URL="$($DK exec "$CID" cat /var/lib/olisar/state.json 2>/dev/null \
      | grep -oE 'https://[A-Za-z0-9._-]+\.ts\.net' | head -1 || true)"
  fi
  [ -z "$URL" ] && URL="$($DC logs 2>/dev/null | grep -oE 'OLISAR_FUNNEL_URL=https://[^ ]+' | tail -1 | cut -d= -f2- || true)"
  [ -n "$URL" ] && break
  sleep 3
done

echo
if [ -n "$URL" ]; then
  say "Olisar is live."
  cat <<EOF

  Dashboard / public URL:   $URL
  Discord OAuth redirect:   ${URL%/}/auth/callback

Next steps:
  1. In the Discord Developer Portal → your app → OAuth2 → Redirects, add:
       ${URL%/}/auth/callback
  2. Open $URL in a browser and sign in with Discord (the account whose ID you allowlisted).

Manage it later with:  cd $DIR && $DC logs -f   |   $DC restart   |   ./olisar-update.sh
(Updates: the desktop app applies them whenever it starts up on a newer build than this
server. Without the app, run ./olisar-update.sh — it pulls the newest stable release,
health-checks it, and rolls back if it doesn't come up. It never moves this server to an
older release than the one it runs; --force does.)
EOF
else
  echo "Couldn't read the public URL yet. Check logs:  cd $DIR && $DC logs -f"
  echo "(Most often: a bad or already-used Tailscale auth key, or Funnel not enabled for the tailnet.)"
fi
