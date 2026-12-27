# Hosting Olisar on a Linux server

Run the Olisar backend (Discord bot, API and web console) on an always-on 64-bit Linux machine so your bot stays online 24/7 while your computer is off. This works on a cloud VM, such as an Oracle Cloud Free Tier Arm instance (`VM.Standard.A1.Flex`, Ubuntu, `arm64`), or on a 64-bit Linux machine you own.

To host on a Mac or Windows PC you own instead, use **Your own server** in the Olisar desktop app. That runs Olisar directly without Docker or this kit.

Public console access uses Tailscale Funnel, which provides a free `https://…ts.net` address without a domain, public IP or open router ports.

## What you need

| Requirement | Details |
| --- | --- |
| 64-bit Linux (`x86-64` or `arm64`) | Docker (not Podman's `podman-docker` wrapper) and at least 2 GB of free disk space where Docker stores its data |
| Discord application | Bot token, OAuth2 client ID and client secret from the [Discord Developer Portal](https://discord.com/developers/applications) |
| Your Discord user ID | Set in `ADMIN_ALLOWLIST` so you can sign in to the console |
| Gemini API key | Required for the bot to reply ([Google AI Studio](https://aistudio.google.com/apikey); the free tier is enough) |
| Tailscale account and reusable auth key | Gives the console its `https://…ts.net` address. On first run, Tailscale may print a link in the logs to enable Funnel for your tailnet. |

All configuration variables are documented in [`.env.example`](.env.example).

## Quick start

On your 64-bit Linux machine, run:

```sh
curl -fsSL https://raw.githubusercontent.com/gcrft123/olisar/main/deploy/bootstrap.sh | bash
```

The script installs Docker and Docker Compose if missing, then prompts for your Discord credentials, Gemini key and Tailscale auth key. It starts the container and prints your `https://…ts.net` console URL along with the OAuth redirect URL.

Add the printed `…/auth/callback` URL under **OAuth2 > Redirects** in the Discord Developer Portal and press **Save Changes**. Then open your console URL in a browser and sign in with Discord.

To install into a folder other than `~/olisar` (for example, if `~/olisar` already holds something else), set `OLISAR_DIR`:

```sh
curl -fsSL https://raw.githubusercontent.com/gcrft123/olisar/main/deploy/bootstrap.sh | OLISAR_DIR="$HOME/olisar-bot" bash
```

## Manual setup

From the `deploy/` folder:

```sh
cp .env.example .env && $EDITOR .env      # fill in your credentials
docker compose up -d                      # pulls the prebuilt image (ghcr.io/gcrft123/olisar)
docker compose logs -f                    # copy the printed OLISAR_FUNNEL_URL=https://…ts.net
```

To build the image locally instead of pulling it (for example, from a git clone), run `docker compose up -d --build`.

## Data and runtime notes

The SQLite database, knowledge uploads and Tailscale node identity (which keeps your URL stable) are stored in the `olisar-data` Docker volume. Leave `SESSION_SECRET` unset; Olisar generates and stores it in that volume on first run.

The image requires Python with loadable SQLite extensions (`sqlite-vec`), which the official `python` base image includes.

Once Olisar runs on a server, the desktop app is optional. You can manage everything from your `…ts.net` console URL in any browser. Don't run both the desktop app and a server on the same Discord bot token at the same time.

## Updating

Run the updater from the bot's folder:

```sh
cd ~/olisar && ./olisar-update.sh
```

The script pulls the newest stable release, pins it by image digest, checks that the container starts healthy, and rolls back automatically if it fails. It never downgrades to an older release on its own. Pass `--tag v2.0.beta-1` to install a specific release, and add `--force` to allow an older release or reinstall the current one.

If you pair the server with the Olisar desktop app, the app runs this same script over SSH whenever it launches on a newer version than the server.

## Several bots on one server

Each bot runs as its own install in a separate folder: `~/olisar` for the first bot, and `~/olisar-<id>` for each extra bot added by the desktop app. Every folder has its own `.env`, container, data volume (`<dir>_olisar-data`) and Tailscale device name.

Docker Compose names each project after its folder, so run `docker compose` and `./olisar-update.sh` inside the folder of the bot you want to manage. Concurrent updates on the same server take turns automatically with `flock`.

## Removing a bot

Run these commands inside the bot's folder (prefix `docker` with `sudo` if your account isn't in the `docker` group). This permanently deletes the bot's data. To keep the database volume as a backup, omit `--volumes`.

```sh
cd ~/olisar && docker compose down --volumes
rm -rf ~/olisar
```
