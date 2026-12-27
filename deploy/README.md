# Hosting the Olisar backend on a Linux server

Run the same unified backend the desktop app runs (API, Discord bot and console) on an always-on 64-bit Linux machine, so the bot stays online 24/7 with your computer off. This works on a cloud VM, such as an **Oracle Cloud Free Tier** Arm instance (`VM.Standard.A1.Flex`, Ubuntu, `arm64`), or on a 64-bit Linux machine you own, such as a home server. (To host on a Mac or Windows PC you own, use the desktop app's **Your own server** option instead; it runs Olisar directly without Docker or this kit.) Public console access uses **Tailscale Funnel** (a free `https://…ts.net` address, with no domain, public IP or open router ports).

## Quick start

On a 64-bit Linux machine:

```sh
curl -fsSL https://raw.githubusercontent.com/gcrft123/olisar/main/deploy/bootstrap.sh | bash
```

The script installs Docker and Docker Compose if they're missing, asks for your Discord credentials, a Gemini key and a Tailscale auth key, starts the container, and prints your `https://…ts.net` address and the OAuth redirect to register. Open the address and sign in with Discord.

To install into a folder other than `~/olisar` (for example, if `~/olisar` already holds something else), set `OLISAR_DIR`:

```sh
curl -fsSL https://raw.githubusercontent.com/gcrft123/olisar/main/deploy/bootstrap.sh | OLISAR_DIR="$HOME/olisar-bot" bash
```

## Manual

```sh
cp .env.example .env && $EDITOR .env      # fill it in
docker compose up -d                      # pulls the prebuilt image (ghcr.io/gcrft123/olisar)
docker compose logs -f                    # copy the printed OLISAR_FUNNEL_URL=https://…ts.net
```

Build locally instead of pulling (for example, from a clone): `docker compose up -d --build`.

## What you need

| Requirement | Details |
| --- | --- |
| 64-bit Linux (`x86-64` or `arm64`) | Docker (not Podman's `podman-docker` wrapper) and at least 2 GB of free disk space where Docker stores its data |
| Discord app | Bot token and OAuth2 client ID and secret from the Developer Portal. Register the printed `…/auth/callback` under **OAuth2 > Redirects**. |
| Your Discord user ID | Set in `ADMIN_ALLOWLIST` so you can sign in to the console |
| Gemini API key | Required for the bot to reply (the free tier is enough) |
| Tailscale account and reusable auth key | Gives the console its `https://…ts.net` address. The first time, Tailscale may ask you to enable Funnel for your tailnet; the logs print the link. |

All settings are in [`.env.example`](.env.example).

## Notes

- Persistence: the SQLite database, knowledge uploads and Tailscale node identity (so the address stays stable) are stored in the `olisar-data` Docker volume.
- Updating: run `./olisar-update.sh` in the bot's folder. It pulls the newest stable release, pins it by digest, checks that it comes up healthy, and rolls back if it doesn't. It never moves the server to an older release than the one it runs; pass `--tag v2.0.beta-1` to pick a release, and `--force` to allow an older one. The desktop app runs this same script over SSH whenever it starts on a newer version than the server, so a server paired with the app stays in step.
- Don't set `SESSION_SECRET`. Olisar generates and stores it on first run.
- The image needs Python with loadable SQLite extensions (`sqlite-vec`); the official `python` base image has this.
- The desktop app is optional once you host on a server. Manage everything from the browser at your `…ts.net` address, and don't run both the desktop app and a server on the same Discord bot token.
- Several bots on one server: each is its own install in its own folder (`~/olisar` for the first, `~/olisar-<id>` for each one the desktop app adds after it), with its own `.env`, container, data volume (`<dir>_olisar-data`) and Tailscale device name. Compose names each project after its folder, so run `docker compose` and `./olisar-update.sh` from the bot's own folder. Updates for different bots on one server take turns (`flock`).
- Removing a bot: run `docker compose down --volumes` in its folder (omit `--volumes` to keep the database volume as a backup), then delete the folder. Prefix `docker` with `sudo` if your account isn't in the `docker` group.
