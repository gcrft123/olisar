<p align="center">
  <img src="docs/logo.png" alt="Olisar" width="96" height="96" />
</p>

<h1 align="center">Olisar</h1>

<p align="center">
  A self-hosted AI bot for Discord with persistent memory, a teachable knowledge base, and a web console for server admins.
</p>

<p align="center">
  <a href="https://gcrft123.github.io/olisar/"><b>Website</b></a>
  &nbsp;·&nbsp;
  <a href="https://github.com/gcrft123/olisar/releases/latest">Download</a>
  &nbsp;·&nbsp;
  <a href="DOCUMENTATION.md">Docs</a>
</p>

---

Olisar is an AI bot for Discord that runs on hardware you control. Members talk to it in channels by name, by @mention, by replying, in DMs, or with `/ask`. You manage everything from a web console that signs admins in with Discord.

Run it from the desktop app on a Mac or Windows PC. To keep the bot online around the clock, deploy it over SSH to a cloud server or an always-on computer you own (Linux, macOS or Windows). Everything Olisar stores stays on the machine running it, with no Olisar cloud holding your data.

Olisar uses your own Google Gemini API key. Google's free tier is enough to run a bot, and turning on billing raises its daily limits with optional monthly budget controls.

## What it does

- Answers in the personality and style you write, with optional unprompted replies, emoji reactions, cooldowns and quiet hours.
- Remembers conversations with channel summaries, semantic recall, remembered facts, member impressions and a server-wide message search index that links back to original posts.
- Learns from web pages, crawled websites, uploaded documents (PDF, DOCX, TXT, Markdown) and a server glossary.
- Reads images attached to messages, describes posted images for search, and generates images (using Gemini with billing on, or Cloudflare Workers AI).
- Lets you configure every channel's mode, role-based access, slash command replies and optional extensions (including dice, calculator, welcome messages and a Star Citizen pack) per server.
- Protects the console with Discord sign-in limited to admins with **Manage Server**, checking permissions on every request.
- Gives members control over their own data with `/privacy`, `/forget-me`, `/dm-indexing` and an optional member portal. Admins can wipe a server's learned data from the console with **Clear memory**.

## Quick start

1. Download and install the desktop app from the [latest release](https://github.com/gcrft123/olisar/releases/latest) (macOS 13+ on Apple silicon, or 64-bit Windows 10+).
2. Create an application in the [Discord Developer Portal](https://discord.com/developers/applications).
3. Open Olisar and walk through the setup wizard. Pick where the bot runs, paste your bot token and client secret, add the redirect URL, press **Add to Discord**, and paste a free [Gemini API key](https://aistudio.google.com/apikey).
4. Sign in to the console with Discord, open **Channels**, set a channel to `both`, and press **Save changes**.

> [!TIP]
> Follow the full [Quick start](DOCUMENTATION.md#quick-start) guide for step-by-step details, or open **Docs** inside the console after signing in.

## Documentation

Read the complete guide in [DOCUMENTATION.md](DOCUMENTATION.md), including:

- [Quick start](DOCUMENTATION.md#quick-start) and [First-run setup wizard](DOCUMENTATION.md#first-run-setup-wizard)
- [Host on a server](DOCUMENTATION.md#host-on-a-server) for 24/7 hosting on a free Oracle Cloud VM or a computer you own (see [deploy/README.md](deploy/README.md) for terminal-only Linux setup)
- [Remote access](DOCUMENTATION.md#remote-access) for sharing the console with other admins over Tailscale Funnel at a free `https://…ts.net` address, with no domain or port forwarding
- [Privacy & data](DOCUMENTATION.md#privacy--data) for what Olisar stores and what gets sent to Google or Cloudflare

The desktop app checks for updates automatically at launch and every six hours, and installs new releases in place when you confirm. Maintainers can check [RELEASING.md](RELEASING.md) for release steps.

## For developers

Olisar runs a Python backend (`discord.py` and FastAPI on one asyncio loop) backed by local SQLite with [`sqlite-vec`](https://github.com/asg017/sqlite-vec) and FTS5 search. The console is a React and TypeScript app built with Vite, packaged in an Electron desktop shell with PyInstaller and a Tailscale Funnel helper.

```text
olisar/    shared core (database, config, runtime, persona, memory, knowledge, Gemini)
bot/       discord.py bot and cogs (conversation, members, slash commands, presence)
api/       FastAPI backend serving the console and Discord OAuth
web/       React + Vite + TypeScript console
desktop/   Electron shell, PyInstaller spec, Tailscale Funnel helper
deploy/    Docker Compose kit and bootstrap script for Linux servers
scripts/   database init and maintenance utilities
arena/     dev-only Discord testbed for evaluating prompt changes (see arena/README.md)
```

See [Build & run from source](DOCUMENTATION.md#build--run-from-source) to set up a local checkout, run tests, or build desktop installers.

## License

Free and open source (MIT).
