# Olisar documentation

Olisar is a self-hosted AI bot for Discord. It runs as your own Discord bot, from a desktop app on your computer or on a server you control (a cloud VM or a Linux, macOS or Windows computer you own), and it uses your own free Google Gemini key.

This file has the same pages as the console's Docs tab, plus the setup guide. If you're new, read [What Olisar is](#what-olisar-is), then [Setup](#setup).

> [!NOTE]
> This file is generated from [web/src/docs.tsx](web/src/docs.tsx) and the Setup chapter below. Edit those, then run `node web/scripts/build-docs-site.mjs` to rebuild this file and `docs/docs.html`. Writing rules are in [web/DOCS_STYLE.md](web/DOCS_STYLE.md).

## Contents

**Start**

- [What Olisar is](#what-olisar-is)
- [Servers](#servers)
- [Talking to Olisar (for members)](#talking-to-olisar-for-members)
- [Slash commands](#slash-commands)

**Setup**

- [Quick start](#quick-start)
- [Install the desktop app](#install-the-desktop-app)
- [Create your Discord application](#create-your-discord-application)
- [First-run setup wizard](#first-run-setup-wizard)
- [Build & run from source](#build--run-from-source)

**Hosting & access**

- [Running multiple bots](#running-multiple-bots)
- [Hosting & your data](#hosting--your-data)
- [Host on a server](#host-on-a-server)
- [Set up a cloud server](#set-up-a-cloud-server)
- [Set up your own server](#set-up-your-own-server)
- [Remote access](#remote-access)
- [Console settings](#console-settings)

**Configure**

- [Persona](#persona)
- [Behavior](#behavior)
- [Models](#models)
- [Channels](#channels)
- [Access control](#access-control)
- [Member portal](#member-portal)
- [Command replies](#command-replies)
- [API keys](#api-keys)

**Knowledge & memory**

- [Knowledge base & glossary](#knowledge-base--glossary)
- [Memory & search](#memory--search)
- [Members](#members)
- [Images](#images)

**Extend**

- [Extensions](#extensions)
- [Write an extension](#write-an-extension)
- [SDK reference](#sdk-reference)
- [Commands & interactions](#commands--interactions)
- [Share extensions as files](#share-extensions-as-files)
- [The marketplace](#the-marketplace)
- [Security & trust](#security--trust)

**Reference**

- [Usage & rate limits](#usage--rate-limits)
- [Privacy & data](#privacy--data)
- [Troubleshooting](#troubleshooting)

## Start

### What Olisar is

Olisar is an AI bot for Discord that you run yourself. Members talk to it in your channels, and it replies using the conversation, what it remembers about the server, pages and documents you add, and web search.

You configure everything from the *console*, a web app included with Olisar.

#### Where to start

| Who you are | Start here |
| --- | --- |
| Installing Olisar for the first time | Follow [Quick start](#quick-start) to get a bot replying |
| Managing a server Olisar is already in | Pick your server in the sidebar and finish the **Get started** list, starting with [Channels](#channels) |
| Talking to Olisar in Discord | Read [Talking to Olisar (for members)](#talking-to-olisar-for-members) |

#### How Olisar runs

One person, the *operator*, installs the Olisar desktop app on a Mac or Windows PC and connects it to their own Discord application. The bot runs either on that computer or on a server you control so it stays online while your computer is off. Everything Olisar stores stays on the machine running it. See [Hosting & your data](#hosting--your-data) and [Host on a server](#host-on-a-server).

Olisar generates replies with Google's Gemini models using the operator's API key. Google's free tier is enough to run the bot, and turning on billing raises its daily limits. Image generation is optional. See [API keys](#api-keys), [Models](#models) and [Usage & rate limits](#usage--rate-limits).

One install can run several bots ([Running multiple bots](#running-multiple-bots)), and each bot can join several servers with separate settings for each ([Servers](#servers)).

#### Who uses what

| Role | Who that is | What they use |
| --- | --- | --- |
| Operator | The person who installed Olisar and owns its Discord application (or is on its Developer Portal team) | The desktop app and the full console for every server the bot is in |
| Admin | Anyone with **Manage Server** on an approved server Olisar is in | The console, for the servers they manage |
| Member | Anyone in a server Olisar is in | Discord ([Talking to Olisar](#talking-to-olisar-for-members)), plus the [member portal](#member-portal) if the server opens it |

Admins sign in with their Discord account. To open the console from another computer, they use its web address once the operator turns on [remote access](#remote-access) or hosts Olisar on a server.

#### The console

The sidebar holds navigation for the selected server, from top to bottom:

- The bot switcher, when you run more than one bot
- The server switcher, which picks the server every tab configures
- A **Get started** checklist of required setup steps, until they are done
- **Search** (<kbd>⌘K</kbd>, or <kbd>Ctrl</kbd>+<kbd>K</kbd> on Windows) to jump to any tab, server, setting or docs page
- The console tabs

| Tab | What it controls | Docs |
| --- | --- | --- |
| **Persona** | Name, personality, bio and test chat | [Persona](#persona) |
| **Behavior** | Reply triggers, unprompted replies, reactions, model, web search and memory | [Behavior](#behavior) |
| **Command replies** | Wording for slash commands and automatic notices | [Command replies](#command-replies) |
| **Channels** | Which channels Olisar reads, remembers, indexes or replies in | [Channels](#channels) |
| **Access** | Allowed and blocked roles, tool PIN rules and the member portal | [Access control](#access-control) |
| **Knowledge** | Knowledge base sources, glossary, search index and **Clear memory** | [Knowledge base & glossary](#knowledge-base--glossary) |
| **Members** | Member profiles, impressions and remembered facts | [Members](#members) |
| **Extensions** | Optional features per server, plus authoring and installs for the operator | [Extensions](#extensions) |
| **API keys** | Gemini and Cloudflare keys, plus monthly budget (operator only) | [API keys](#api-keys) |
| **Usage** | Daily quota or monthly spend across all servers | [Usage & rate limits](#usage--rate-limits) |
| **Docs** | This documentation | |

The drawer at the bottom of the sidebar shows whether the bot is online. Tap or drag it up for the console's web address, your signed-in account, **Settings** and **Log out**. App-wide preferences are in **Settings** ([Console settings](#console-settings)).

#### Save changes

Settings tabs hold your edits until you save them. When a tab has unsaved edits, a bar at the bottom shows "You have unsaved changes." Press **Save changes** (or <kbd>⌘S</kbd>, <kbd>Ctrl</kbd>+<kbd>S</kbd> on Windows) to apply them, or **Reset** to discard them. For a few seconds after saving, **Undo** restores the previous values.

Saved changes take effect on Olisar's next reply with no restart needed. If you switch tabs or servers before saving, the console asks whether to save first.

### Servers

One Olisar bot can be in many Discord servers at once. Each server keeps its own settings, memory and knowledge, and the console edits one server at a time.

#### Switch servers

Open the server switcher at the top of the sidebar and pick a server. Every tab then reads and saves settings for that server. The console remembers your last pick in this browser, and **Search** (<kbd>⌘K</kbd>) lists your servers too.

The operator sees every approved server the bot is in. Other admins see only servers where they had **Manage Server** when they signed in. If you recently received **Manage Server**, or Olisar joined a new server you manage, open the drawer at the bottom of the sidebar, press **Log out**, and sign in again.

Losing **Manage Server** takes effect right away. The server disappears from your switcher, and losing it on every server signs you out.

#### Add Olisar to another server

1. Open the server switcher at the top of the sidebar.
2. Choose **Add to a server**. To let someone else add it, choose **Copy invite link** and send them the link.
3. In Discord, pick the server and authorize the bot. Discord lists only servers where you have **Manage Server**.

Olisar joins the server. If the server is approved automatically (see below), it appears in the operator's switcher right away, and other admins see it after signing in again. Otherwise it waits for the operator to approve it.

The invite asks only for the permissions Olisar uses to read channels, reply, react and run slash commands. It never asks for moderation permissions or **Mention Everyone**. See [Create your Discord application](#create-your-discord-application) for the full list.

If **Public Bot** is off in the Discord Developer Portal, only the operator sees **Add to a server** and **Copy invite link**. Discord lets only the application's owners invite a private bot.

Every new server starts with default settings. Its persona and name trigger use the bot's name in that server. Every channel starts as `off`, so Olisar stays quiet until an admin picks reply channels on the Channels tab ([Channels](#channels)).

#### Approve a server

Anyone with **Manage Server** can invite a public bot to their server. To prevent strangers from using your bot and API quota, Olisar ignores new servers until the operator approves them.

Three kinds of server are approved automatically when Olisar joins:

- The main server
- The first server the bot joins
- Any server owned by the operator

Every other server waits for approval, including servers the operator added without owning them. While a server waits, Olisar ignores its messages, stores and indexes nothing there, hides its slash commands, and blocks its admins from signing in.

The operator sees a notice at the top of the console for each waiting server, with two buttons:

| Button | What happens |
| --- | --- |
| **Approve** | Olisar starts working in the server, adds its slash commands, and lists it in the switcher |
| **Leave server** | Olisar leaves the server. The bot must be online for this to work |

You can't revoke approval from the console. To stop Olisar from working in an approved server, remove the bot from that server in Discord.

#### Remove Olisar from a server

Kick the bot from the server in Discord like any other bot. The server drops off the switcher. Its stored data stays on the machine running Olisar, so re-adding the bot restores the server's settings, memory and approval.

> [!NOTE]
> **Clear memory before you remove the bot**
> Once the bot leaves, the server is no longer in the switcher and you can't clear it from the console. To erase what Olisar learned there, select the server and press **Clear memory** on the Knowledge tab first ([Knowledge base & glossary](#knowledge-base--glossary)).


#### The main server

The main server is the one you added the bot to in the [setup wizard](#first-run-setup-wizard), or the one you chose under **Main server** if the bot was already in several servers. It differs from other servers in three ways:

- It's approved automatically when Olisar joins.
- Direct messages with Olisar use its settings.
- Its **About me** field on the Persona tab sets the bot's Discord bio. A bot has only one bio, so **About me** on other servers isn't shown anywhere.

#### Direct messages

Because a DM isn't inside any server, Olisar uses the main server's persona, **Reply in DMs** toggle, access rules, knowledge base and extensions when answering DMs.

Discord lets anyone who shares a server with Olisar send it a DM. Members who aren't in the main server still get replies, but without the main server's knowledge base, glossary or extensions. If the main server limits Olisar to certain roles, members outside the main server get no reply in DMs ([Access control](#access-control)).

#### What's per server and what's shared

| Setting or data | Scope |
| --- | --- |
| Persona | Per server, except **About me**, which comes from the main server |
| Behavior | Per server |
| Channels | Per server |
| Access rules, member portal and tool PIN actions | Per server |
| Command replies | Per server |
| Knowledge base and glossary | Per server |
| Conversation memory, impressions and remembered facts | Per server |
| Message search index | Per server |
| Extension toggles and extension settings | Per server |
| Installed extensions | Shared. The operator installs an extension once, and each server turns it on or off |
| API keys, including **UEX API token** on Star Citizen | Shared. Only the operator can view or change them |
| Tool PIN | Shared. One PIN applies to every server |
| Gemini quota and the Usage tab | Shared. Every server draws from the same daily quota or monthly budget |
| **Web searches per day** (**per month** with billing on) | Per server cap, drawing from a shared Google search allowance |
| Direct messages | Follow the main server |
| A member's `/forget-me` | Covers every server Olisar is in, plus DMs |

Access rules control who can talk to Olisar inside one server. They don't change who can open the console; that always depends on **Manage Server** in Discord.

### Talking to Olisar (for members)

Olisar is an AI bot in your Discord server. Talk to it the way you'd talk to anyone else in a channel, and it replies right there.

Your server's admins pick which channels Olisar replies in, and they can limit it to certain roles.

#### Get Olisar's attention

| Way | How to do it |
| --- | --- |
| Say its name | Include its name anywhere in your message, in any capitalization: "olisar, when does the raid start?" |
| @mention it | Tag the bot in your message |
| Reply to it | Use Discord's **Reply** on one of Olisar's messages |
| DM it | Send it a direct message |
| `/ask` | Run `/ask` with your question in any channel |

By default its name is whatever the bot is called in your server, though admins can add nicknames. Talking about Olisar in passing usually doesn't trigger a reply. It answers "thanks olisar" and "olisar, you there?", while letting "olisar was down earlier" or "I already asked olisar" pass by.

`/ask` works even in channels where Olisar doesn't normally reply, and everyone in the channel sees the answer. Slash commands work only inside a server, so in a DM, write to it normally. See [Slash commands](#slash-commands) for the full list.

Olisar answers DMs unless your server turned them off. In threads and forum posts, it follows the parent channel's settings.

##### Ask about another message or an image

To ask about someone else's message, use Discord's **Reply** on that message and include Olisar's name or @mention. For example, reply to an event announcement with "olisar, is there a later one?" Olisar reads the message you replied to for context.

Olisar looks only at images attached to the message that calls on it, up to three per message. To ask about a screenshot, attach the image directly to your question instead of replying to someone else's attachment.

#### What you can ask for

Ask in your own words. You don't need commands for any of these:

| Ask it to | Example |
| --- | --- |
| Answer a question about the server | "olisar, what are the rules for the art channel?" |
| Find an older post | "olisar, where did someone post the modpack link?" |
| Search the web | "olisar, when does the new season start?" |
| Look at an image | Attach a screenshot: "olisar, why won't this connect?" |
| Generate an image | "olisar, draw our mascot as a pirate" |
| Catch you up on a channel | "olisar, catch me up" |
| Remember something about you | "olisar, remember that I'm on EU time" |
| Set a reminder | "olisar, remind me in 2 hours to start the server" |
| Post in another channel for you | "olisar, tell #announcements the event is live" |
| DM someone for you | "olisar, DM Sam that I'll be late" |

A few limits apply:

- When searching the server, Olisar checks only channels you can open yourself and links to the original message.
- Web search and image generation depend on your server's setup, and both pause if their allowance runs out. One reply can generate up to two images.
- Catch-ups work only in channels where Olisar keeps conversation memory.
- Reminders arrive by DM unless you ask for them in the channel. Ask "what are my reminders?" to list them, or ask Olisar to cancel one.
- Olisar posts in another channel for you only if you have permission to post there. It sends at most 20 DMs to other server members for you per day.

Your server may also have extensions turned on that add extra features or slash commands.

#### When Olisar joins in on its own

If your admins allow it, Olisar can occasionally join a conversation without being called on, or react to a message with an emoji. It may also answer a quick "thanks" or finished request with a reaction instead of a reply. See [Behavior](#behavior).

#### If Olisar doesn't answer

| Reason | What to try |
| --- | --- |
| Olisar isn't set to reply in this channel | Use `/ask` instead, or ask an admin which channels it replies in |
| Your server limits Olisar to certain roles | Run `/ask` to check; Olisar tells you privately if you don't have access |
| You mentioned its name in passing | @mention it or use Discord's **Reply** on one of its messages |
| You sent several requests quickly | Wait a moment and ask again. Olisar answers up to 8 messages in a burst, then about 1 every 15 seconds. It tells you once when you hit the limit |

#### Your data

Olisar keeps messages from channels it remembers, a searchable index of server messages, facts it remembers about you, and a short private impression of how you chat. See [Privacy & data](#privacy--data) for the full list.

| If you want to | Do this |
| --- | --- |
| See what Olisar keeps and how to delete it | Run `/privacy`. Only you see the reply |
| Delete everything stored about you | Run `/forget-me` |
| Delete everything and stop Olisar recording you | Run `/forget-me` with `stop_remembering: true` |
| Stop Olisar saving your DMs | Run `/dm-indexing` with `enabled: false`, or tell it "stop saving my DMs" in a DM |
| View, export or delete single facts | Open the [member portal](#member-portal), if your server enabled it (`/privacy` includes the link) |

These privacy commands work for everyone, even if your server limits who can chat with Olisar.

Olisar searches and recalls your DMs only inside that same DM. One exception applies. If Olisar remembers a fact about you during a DM, it saves that fact under the bot's main server. That server's admins can view it, and Olisar can bring it up there. When you edit or delete a message in Discord, Olisar updates or removes its copy.

### Slash commands

Every slash command Olisar adds to an approved Discord server, who can run it, and what it does. Type `/` in any channel to view the list in Discord.

Slash commands work only inside a server, not in DMs. Unapproved servers don't get slash commands ([Servers](#servers)). Each command description uses your bot's name, while the admin group is always `/olisar`.

Options in brackets (`[hours]`) are optional. Access rules come from the Access tab ([Access control](#access-control)), and server admins always pass them.

#### Member commands

| Command | Who can run it | Who sees the reply | What it does |
| --- | --- | --- | --- |
| `/ask prompt` | Allowed members | Everyone in the channel | Asks Olisar a question from any channel |
| `/catchup [hours]` | Allowed members | Everyone in the channel | Summarizes what you missed in this channel |
| `/privacy` | Everyone | Only you | Shows what Olisar stores and how to delete it |
| `/forget-me [stop_remembering]` | Everyone | Only you | Deletes what Olisar stored about you |
| `/dm-indexing [enabled]` | Everyone | Only you | Turns saving of your DMs on or off |
| `/ping` | Everyone | Only you | Checks that Olisar is online and shows latency in milliseconds |

##### `/ask prompt`

Olisar answers using its normal memory, search and tools. It works in every channel, even channels set to `off`. If access rules block you, or you hit the rate limit, only you see the refusal.

##### `/catchup [hours]`

Olisar summarizes recent activity in the current channel as bullet points. Without `hours`, it covers everything since your last message there, or the last 24 hours if you haven't posted. It works only in channels set to `memory` or `both` ([Channels](#channels)). Asking "catch me up" in chat does the same thing.

##### `/forget-me [stop_remembering]`

Deletes everything Olisar stored about you across every server it's in and in your DMs. This removes your messages, remembered facts, impression, search index entries, reminders and pending blank-reply reports. The reply reports how many messages and facts were deleted.

With `stop_remembering: true`, Olisar also stops recording you everywhere from then on, including servers it joins later. No slash command reverses this opt-out. You can turn recording back on per server in the [member portal](#member-portal) if the server has opened it.

> [!WARNING]
> **Deletion can't be undone**
> Once `/forget-me` runs, Olisar can't restore the deleted messages or facts.


##### `/dm-indexing [enabled]`

With `enabled: false`, Olisar stops saving and indexing your DMs. It still answers them, but it can't recall earlier DMs. Run it with `enabled: true` (or no option) to start saving again. Messages already saved stay until you run `/forget-me`. You can also tell Olisar "stop saving my DMs" in a DM.

#### Admin commands

| Command | Who sees the reply | What it does |
| --- | --- | --- |
| `/olisar watch` | Only you | Sets this channel to `both` |
| `/olisar unwatch` | Only you | Sets this channel to `off` |
| `/olisar status` | Only you | Shows this channel's mode |
| `/olisar learn-url url` | Only you | Adds one web page to the knowledge base |
| `/olisar learn-site url [depth] [max_pages]` | Only you | Crawls a website into the knowledge base |
| `/olisar learn-doc file` | Only you | Uploads a document to the knowledge base |
| `/olisar sources` | Only you | Lists knowledge base sources |
| `/olisar forget-source source_id` | Only you | Removes one knowledge base source |
| `/olisar proactive enabled [level]` | Only you | Turns unprompted replies on or off |
| `/olisar reindex` | Only you | Indexes older channel messages for search |
| `/olisar clear-index` | Only you | Empties the server's message search index |
| `/killswitch extension` | Only you | Immediately turns off an extension in this server |

> [!NOTE]
> **Who can run admin commands**
> By default, Discord shows `/olisar` and `/killswitch` only to members with **Manage Server**. An admin can change that in Discord under **Server Settings > Integrations**. Olisar doesn't check again, so anyone Discord allows can run them.


##### `/olisar watch`, `unwatch` and `status`

`watch` sets the channel to `both` (read, remember and reply). `unwatch` sets it to `off`. `status` prints its current mode. Use the Channels tab for other modes ([Channels](#channels)).

Run these inside the channel itself. Threads and forum posts follow their parent channel's mode, so running them inside a thread doesn't change how Olisar behaves there.

##### Knowledge base commands

| Command | Options and limits |
| --- | --- |
| `/olisar learn-url url` | Needs a full `http://` or `https://` address. Olisar reads it in the background |
| `/olisar learn-site url [depth] [max_pages]` | `depth` is link hops from the start page (0 to 3, default 1). `max_pages` is 1 to 100 (default 25). Values outside those ranges are clamped |
| `/olisar learn-doc file` | Accepts PDF, DOCX, TXT or Markdown up to 10 MB. This is the only way to add a document |
| `/olisar sources` | Lists up to 25 sources with id, status, type, title and any error |
| `/olisar forget-source source_id` | Removes the source with that id (from `/olisar sources`) and everything read from it |

See [Knowledge base & glossary](#knowledge-base--glossary) for how Olisar refreshes and searches sources.

##### `/olisar proactive enabled [level]`

Turns unprompted replies on (`true`) or off (`false`). `level` sets eagerness: `low` (rare, high-confidence), `medium` (balanced) or `high` (chatty). Leave `level` blank to keep the current level, which starts at `low`. See [Behavior](#behavior) for cooldowns and quiet hours.

##### `/olisar reindex` and `/olisar clear-index`

`reindex` scans past messages across every channel Olisar can read, in the background, so older messages appear in search. New messages are indexed automatically as they arrive.

`clear-index` empties the server's search index and stops any running reindex. New messages keep indexing, and `reindex` rebuilds history. Conversation memory and the knowledge base aren't affected ([Memory & search](#memory--search)).

##### `/killswitch extension`

Turns off an extension in this server starting on the next message. Pick an enabled extension from the list (or type its name), or pick **⚠ All extensions** to turn them all off. Turn extensions back on from the Extensions tab ([Extensions](#extensions)).

#### Extension commands

Extensions can add slash commands, such as the Star Citizen extension's `/citizen username`. Once the operator installs an extension, its commands appear in every approved server, even where the extension is off. Running a command while its extension is off replies that the extension is disabled.

Each extension sets who can see its commands, and admins can adjust that in Discord under **Server Settings > Integrations**. Extension commands can't override Olisar's built-in commands. See [Extensions](#extensions) for details.

## Setup

### Quick start

This guide gets Olisar running on your computer and answering in one Discord channel.

#### What you need

- A Mac (macOS 13 or later, Apple silicon) or a Windows PC (Windows 10 or later, 64-bit)
- A Discord account with **Manage Server** on the server you want to add Olisar to
- A Google account, for a free Gemini API key

#### Set up Olisar

1. Download and install the Olisar desktop app from the [latest release](https://github.com/gcrft123/olisar/releases/latest), then open it to start the setup wizard ([Install the desktop app](#install-the-desktop-app)).
2. Open the [Discord Developer Portal](https://discord.com/developers/applications) in your browser, press **New Application**, name your bot, and create it ([Create your Discord application](#create-your-discord-application)).
3. In the Olisar wizard, choose **Local unshared hosting** and press **Continue**.
4. In the Developer Portal, open **Bot**, press **Reset Token**, and copy the token. Paste it into **Bot token** in the wizard, wait for "Connected as", then press **Continue**.
5. In the Developer Portal, open **OAuth2**, press **Reset Secret**, and copy the secret. Paste it into **Client secret** in the wizard and wait for "Secret matches".
6. On that same **OAuth2** page, under **Redirects**, paste the **Redirect URL** from the wizard and press **Save Changes**. When the row switches to **Added**, press **Continue**.
7. Press **Add to Discord**, pick your server in Discord, and authorize the bot. Wait for "In" and your server's name, then press **Continue**.
8. Open [Google AI Studio](https://aistudio.google.com/apikey), create a key, and paste it into **Gemini API key**. Wait for "Key works", then press **Finish & start the bot** ([First-run setup wizard](#first-run-setup-wizard)).
9. Press **Continue with Discord**, approve sign-in in your browser, and return to Olisar.
10. Open **Channels** in the sidebar. Pick a channel such as `#general`, change its mode from `off` to `both`, and press **Save changes**.
11. Open that channel in Discord and say hello using the bot's name or an @mention.

#### Where to go next

| If you want to | Read |
| --- | --- |
| Keep the bot online while your computer is off | [Host on a server](#host-on-a-server) |
| Let other server admins open the console | [Remote access](#remote-access) |
| Change the bot's name, tone and personality | [Persona](#persona) |
| Teach it web pages, documents or server terms | [Knowledge base & glossary](#knowledge-base--glossary) |
| Share a guide with your server's members | [Talking to Olisar (for members)](#talking-to-olisar-for-members) |

### Install the desktop app

Olisar runs as a desktop app on a Mac or Windows PC. Download the installer from the [latest release](https://github.com/gcrft123/olisar/releases/latest), install it, and open it to start the [setup wizard](#first-run-setup-wizard).

#### Requirements

| | macOS | Windows |
| --- | --- | --- |
| System | macOS 13 or later, Apple silicon | Windows 10 or later, 64-bit |
| Download | `Olisar-<version>-arm64.dmg` | `Olisar.Setup.<version>.exe` |
| First open | macOS asks to confirm an app downloaded from the internet | SmartScreen warns about an unknown publisher |

There's no desktop installer for Intel Macs or Linux. On those machines, [host Olisar on a server](#host-on-a-server) or [build it from source](#build--run-from-source).

Bots running on your computer stay online only while the app is open and the computer is awake. To keep a bot online while your computer is off, choose **Cloud server hosting** or **Your own server** in the wizard instead ([Host on a server](#host-on-a-server)).

#### Install on macOS

1. Download `Olisar-<version>-arm64.dmg` from the [latest release](https://github.com/gcrft123/olisar/releases/latest).
2. Double-click the `.dmg` file to open it.
3. Drag **Olisar** into **Applications**.
4. Open Olisar from your Applications folder.
5. When macOS asks whether to open an app downloaded from the internet, choose **Open**.

The Mac app is signed and notarized by Apple, so that single confirmation is all Gatekeeper asks for. Always run Olisar from Applications instead of from the disk image. Olisar updates itself by replacing the copy it runs from, which fails on a disk image.

#### Install on Windows

1. Download `Olisar.Setup.<version>.exe` from the [latest release](https://github.com/gcrft123/olisar/releases/latest).
2. Run the installer. Windows SmartScreen shows "Windows protected your PC" because the installer isn't code-signed.
3. Choose **More info**, then choose **Run anyway**.

The installer runs with no prompts, installs Olisar for your Windows account, and opens it automatically.

#### Keep Olisar running or quit

Closing the Olisar window doesn't stop your bots. The app keeps running with every local bot online. Its icon stays in the macOS menu bar or the Windows notification area (check under the `^` overflow arrow if you don't see it). To reopen the window, click the icon and choose **Open Dashboard**, or launch Olisar again.

To stop Olisar, click the icon and choose **Quit Olisar** (or press <kbd>⌘Q</kbd> on macOS). Quitting takes every local bot offline in Discord. See [Hosting & your data](#hosting--your-data) for every item in the menu.

Olisar doesn't launch automatically when you sign in to your computer. After a restart, open Olisar again, or add it to your macOS login items or Windows startup apps.

#### Updates

You install Olisar once. The desktop app checks GitHub for new releases when it opens and every six hours after that, then updates in place when you confirm ([Console settings](#console-settings)).

Releases marked **Pre-release** on GitHub are betas. If you download and install a pre-release manually, the app stays on the Beta update channel until you switch back to Stable.

### Create your Discord application

Olisar connects to Discord as your own bot, so you create a free application in the [Discord Developer Portal](https://discord.com/developers/applications). You can create it before launching the [setup wizard](#first-run-setup-wizard) or while the wizard is open. The wizard links directly to each portal page as you go.

Each bot needs its own Discord application. To run more than one bot, repeat these steps for each one ([Running multiple bots](#running-multiple-bots)).

#### Create the application

1. Open the [Discord Developer Portal](https://discord.com/developers/applications) in your browser and sign in with your Discord account.
2. On the **Applications** page, press **New Application**.
3. Type a name for your bot, agree to the terms, and press **Create**.
4. In the left menu, open **Bot**. Here you can also change the bot's username and avatar, which appear in Discord and the Olisar console.
5. On the **Bot** page, press **Reset Token** and confirm. Copy the *bot token* (the password Olisar uses to connect to Discord as your bot) and paste it into the wizard's **Bot token** field.
6. In the left menu, open **OAuth2**.
7. On the **OAuth2** page, press **Reset Secret** and confirm. Copy the *client secret* (the password Olisar uses to verify Discord sign-ins for the console) and paste it into the wizard's **Client secret** field.
8. Stay on the **OAuth2** page. Under **Redirects**, paste each *redirect URL* (the web address Discord returns you to after signing in) shown in the wizard, then press **Save Changes**.

If you choose **Cloud server hosting** or **Your own server** in the wizard, skip step 8 for now. The server panel gives you the redirect URL after deployment.

#### What Olisar configures automatically

When you paste the bot token, Olisar reads your Discord application and sets up what Discord allows it to change. *Intents* are Discord switches that let a bot read message text and member lists.

| Setting | What Olisar does |
| --- | --- |
| **Message Content Intent** and **Server Members Intent** | Turns both on automatically while the bot is in fewer than 100 servers. At 100 or more servers, turn them on manually under **Bot > Privileged Gateway Intents**. |
| **Presence Intent** | Leaves it alone. Olisar doesn't need it. |
| Client ID | Reads it from the bot token, so you don't need to copy it. |
| Invite link | Builds the wizard's **Add to Discord** link with only the permissions listed below. |
| **Add App** on the bot's profile | Updates the default install link to add the bot along with its commands. Leaves any custom install link alone. |

#### Settings you control

| Setting | Portal page | What to set |
| --- | --- | --- |
| Redirect URLs | **OAuth2 > Redirects** | Paste every URL Olisar shows and press **Save Changes**. Discord doesn't let apps register their own redirect URLs. |
| **Requires OAuth2 Code Grant** | **Bot** | Leave this off. If it's on, the invite link fails and the wizard warns you. |
| **Public Bot** | **Bot** | On (Discord's default) lets anyone with the invite link add your bot, and Olisar waits for your approval before answering there ([Servers](#servers)). Off restricts invites to you. |

#### Permissions the invite asks for

The **Add to Discord** link requests the `bot` and `applications.commands` scopes (the second adds slash commands) plus seven permissions:

| Permission | What Olisar uses it for |
| --- | --- |
| **View Channels** | Viewing channels it's allowed in |
| **Send Messages** | Posting replies |
| **Send Messages in Threads** | Replying in threads and forum posts |
| **Read Message History** | Reading recent messages for context |
| **Embed Links** | Posting embeds, such as extension cards |
| **Attach Files** | Posting generated images |
| **Add Reactions** | Reacting to messages with emoji |

Olisar doesn't ask for roles, moderation permissions, webhooks, pins or voice. It also omits **Mention Everyone**, so Olisar can't ping `@everyone` or `@here` unless server admins grant that permission to its role and allow those pings in [Behavior](#behavior).

#### Who owns the application

The Discord account that owns the application is Olisar's *operator*. The operator can manage every server the bot joins and change install-wide settings like API keys ([Hosting & your data](#hosting--your-data)).

If you create the application under a Discord developer team, the team owner and every team member who has accepted their invite count as operators, except members with the Read-only role.

### First-run setup wizard

The setup wizard connects Olisar to your Discord application, your server and your Gemini API key. It opens automatically the first time you start the [desktop app](#install-the-desktop-app), and again whenever you add another bot ([Running multiple bots](#running-multiple-bots)).

Create your application in the [Discord Developer Portal](https://discord.com/developers/applications) and keep that tab open while you work through the wizard ([Create your Discord application](#create-your-discord-application)). As you paste each credential, the wizard checks it automatically and shows a status line under the field. If anything is missing, **Continue** tells you what to finish. **Back** returns to the previous step without clearing your entries.

#### Choose where Olisar runs

The first screen asks where the bot should run. Pick the option that matches how you want to host it. Changing your mind later means moving the bot under **Settings > Bots**.

| Choice | Where the bot runs | What changes in the wizard |
| --- | --- | --- |
| **Local unshared hosting** | On this computer. Console opens only here ([Hosting & your data](#hosting--your-data)). | Shortest path, with one local redirect URL |
| **Local shared hosting** | On this computer, with a free `https://…ts.net` web link so other admins can sign in ([Remote access](#remote-access)) | Adds a Tailscale step and a second redirect URL |
| **Cloud server hosting** | On a Linux cloud VM, staying online while this computer is off ([Set up a cloud server](#set-up-a-cloud-server)) | Requires a Gemini key, skips redirect URLs until after deploy, and adds a deploy step |
| **Your own server** | On a Linux, macOS or Windows computer you own ([Set up your own server](#set-up-your-own-server)) | Requires a Gemini key, skips redirect URLs until after deploy, and adds a deploy step |

If another machine already runs Olisar and you want to connect the desktop app to it, press **Connect to existing server** on this first screen instead ([Host on a server](#host-on-a-server)).

#### Step-by-step setup

1. In the Olisar wizard, pick one of the four hosting choices and press **Continue**.
2. In your browser, open your application's **Bot** page in the [Discord Developer Portal](https://discord.com/developers/applications). Press **Reset Token** and copy the *bot token* (the password that lets Olisar log in as your bot).
3. Back in Olisar, paste the token into **Bot token**. Wait for "Connected as" and your bot's name. Olisar also turns on the *intents* (Discord switches that allow reading message text and member lists) automatically. Press **Continue**.
4. For **Local shared hosting** only: open [Tailscale Settings > Keys](https://login.tailscale.com/admin/settings/keys), create an auth key with **Reusable** turned on, and paste it into **Tailscale auth key**. Change **Device name (optional)** if you like, press **Enable remote access**, wait for **Live** and your web address, then press **Continue**.
5. In the Developer Portal, open your application's **OAuth2** page. Press **Reset Secret** and copy the *client secret* (the password Olisar uses to verify Discord console sign-ins).
6. Back in Olisar, paste the secret into **Client secret** and wait for "Secret matches".
7. For **Local unshared hosting** and **Local shared hosting** only: stay on the Developer Portal's **OAuth2** page. Under **Redirects**, paste every *redirect URL* (the address Discord sends you back to after signing in) shown in the wizard, then press **Save Changes** in the portal. Wait until each row switches from **Copy** to **Added**, then press **Continue**.
8. In Olisar, press **Add to Discord** (or press **Copy link** to send the invite to someone with **Manage Server**). In Discord, pick your server and authorize the bot. Wait for "In" and your server's name. If the bot is already in more than one server, choose its **Main server** (its settings also apply in DMs; see [Servers](#servers)). Press **Continue**.
9. In your browser, open [Google AI Studio](https://aistudio.google.com/apikey), create an API key, and paste it into **Gemini API key** in Olisar. Wait for "Key works · free tier" or "Key works · billing on".
10. For local hosting, press **Finish & start the bot**. For **Cloud server hosting** or **Your own server**, press **Continue**, fill in the deploy screen below, and press **Deploy to server**.

If step 3 warns about **Public Bot** or **Requires OAuth2 Code Grant**, see [Create your Discord application](#create-your-discord-application).

#### Redirect URLs

Discord sends you back to Olisar after you sign in, and only to addresses listed on your application's **OAuth2** page. Discord doesn't let apps register redirect URLs automatically, so you paste them by hand. **Continue** stays disabled until every listed URL switches from **Copy** to **Added**.

| Hosting choice | Redirect URLs |
| --- | --- |
| **Local unshared hosting** | `http://127.0.0.1:8723/auth/callback` |
| **Local shared hosting** | `http://127.0.0.1:8723/auth/callback`, plus your `https://…ts.net/auth/callback` address from the remote access step |
| **Cloud server hosting** and **Your own server** | None during the wizard. The server panel shows the server's redirect URL after deployment. |

If a URL doesn't switch to **Added**, check that you pasted it without extra spaces and pressed **Save Changes** in the Developer Portal.

#### Gemini and image keys

Olisar can't answer messages without a Gemini API key. With local hosting you can leave **Gemini API key** blank and add it later under **API keys** ([API keys](#api-keys)). **Cloud server hosting** and **Your own server** require a key in the wizard because the server can't start without one.

A free Gemini key is enough to start, and you can turn on billing later ([Models](#models)). When the wizard detects a free-tier key, it notes that Google may use what members send to improve its products (except in the EEA, UK and Switzerland). Turning on billing stops that ([Privacy & data](#privacy--data)). Cloudflare keys for image generation aren't part of the wizard; add them later under **API keys**.

#### Deploy to a server

If you picked **Cloud server hosting**, copy the **SSH public key** shown in the wizard and add it when creating your VM. Paste the server's **VM public IP address** (open **User and port** if your VM doesn't use `ubuntu` on port `22`), paste a reusable **Tailscale auth key**, and press **Deploy to server**. See [Set up a cloud server](#set-up-a-cloud-server) for creating a free Oracle Cloud VM.

If you picked **Your own server**, enter **Address**, **User** and **Port**. Under **How Olisar signs in**, choose **Password** or **SSH key**, press **Check connection** to inspect the machine, paste a **Tailscale auth key**, and press **Deploy to server**. See [Set up your own server](#set-up-your-own-server) for turning on SSH and what Olisar installs.

Keep the Olisar window open while it installs and starts the bot. A server bot has up to 7 minutes to come up.

If another one of your bots already runs on a server, the deploy step offers that server alongside **A new server** (for cloud servers) or **A different server** (for your own server). Pick the existing server to deploy beside your other bot with no extra SSH setup; you still need a new Tailscale auth key for this bot.

#### After you finish

With local hosting, the bot starts and the window switches to the sign-in screen. Press **Continue with Discord**. Your browser opens Discord's sign-in page; approve it there and return to the app. Sign in with the account that owns the Discord application, or any account with **Manage Server** on a server the bot is in.

Once signed in, the console opens with a **Get started** checklist under the server switcher. Each item checks itself off once complete, and the list disappears when the required items are done.

| Checklist item | What to do |
| --- | --- |
| **Choose reply channels** | Every channel starts as `off`. Pick at least one channel to reply in ([Channels](#channels)). |
| **Add a Gemini key** | Shown until a Gemini key is saved under **API keys**. |
| **Turn on images** | Optional. Completed once Gemini makes images on a billed key or Cloudflare keys are saved ([Images](#images)). |

With **Cloud server hosting** or **Your own server**, the window becomes the server panel, **Your Olisar server**. Copy the **Redirect URL** it displays, add it under **OAuth2 > Redirects** in the Developer Portal, press **Save Changes**, and then press **Open console**.

#### Troubleshooting

##### "Discord didn't accept that token"

The token has a typo, or you pressed **Reset Token** again after copying it. In the Developer Portal, open **Bot**, press **Reset Token**, copy the new token, and paste it again.

##### The wizard asks you to turn on intents

Discord didn't let Olisar turn on **Message Content Intent** and **Server Members Intent** automatically, which happens once an application is in 100 or more servers. In the Developer Portal, open **Bot**, scroll to **Privileged Gateway Intents**, and turn both switches on. The wizard detects them within a few seconds.

##### Sign-in fails after setup

Discord rejects sign-ins unless the redirect URL matches the exact port. The desktop app listens on port 8723 by default, but if another app is using port 8723 when Olisar starts, Olisar picks another port and the local redirect URL changes. Quit the program using port 8723 and reopen Olisar.

### Build & run from source

This page is for developers working on Olisar itself. It covers setting up a checkout, running the backend and console with hot reload, running tests, and building desktop installers.

#### Requirements

| Tool | Version | Used for |
| --- | --- | --- |
| [uv](https://docs.astral.sh/uv/) | Recent | Python environment and dependencies |
| Python | 3.13 on macOS, 3.12 on Windows | Backend runtime (let `uv` install it below) |
| Node.js | 22.12 or newer | Console build and Electron desktop app |
| Go | Version in `desktop/funnel-sidecar/go.mod` | Remote access helper in desktop builds. Set `GOTOOLCHAIN=go1.26.4` if you have Go 1.27 installed, since builds on 1.27 fail to join a tailnet |

`quickjs`, which runs extensions, has no prebuilt wheel for Python 3.13. On macOS, `uv` compiles it from source using the Xcode Command Line Tools (`xcode-select --install`). On Windows it doesn't compile, so use Python 3.12. Run all commands below in a bash shell (Git Bash works on Windows).

#### Set up a checkout

From the repo root, create a managed Python environment, install all dependencies and extras, and build the console:

```bash
uv venv --managed-python --python 3.13   # --python 3.12 on Windows
uv sync --all-extras
cd web && npm install && npm run build && cd ..
```

Plain `uv sync` omits extras and uninstalls them if present. The `knowledge` extra provides the web crawler and PDF/DOCX readers the bot requires; `dev` provides PyInstaller, Ruff and Alembic. `npm run build` runs the design lint and type check, then outputs the console bundle to `web/dist`, which the backend serves.

#### SQLite extensions on macOS

Olisar loads `sqlite-vec` into every database connection through SQLite's extension API. On a Python build without that API, the backend fails on its first database query, and `desktop/backend.spec` refuses to bundle. Apple's system Python and the python.org macOS installer both disable it. Managed CPython builds from `uv` enable it, which matches CI release builds.

Verify your environment with this command; it must print `True`:

```bash
uv run python -c "import sqlite3; print(hasattr(sqlite3.connect(':memory:'), 'enable_load_extension'))"
```

#### Run the backend

```bash
uv run python -m olisar.runtime
```

This runs one bot and serves the console at `http://127.0.0.1:8000`. At startup it prints a link shaped like `http://127.0.0.1:8000/auth/local?token=…`. Open that link instead of the bare URL. Local-only controls such as the setup wizard and remote access require this launch's local token (the desktop app supplies it automatically), and opening the link stores it as a browser cookie. The token is also saved to `local-token` in the data folder.

| Option | Default | What it does |
| --- | --- | --- |
| `--port N` | `8000`, or `OLISAR_PORT` | Port to serve the console on |
| `--host H` | `127.0.0.1`, or `OLISAR_HOST` | Address to listen on |
| `--gateway` | Off | Runs every bot on the install in separate worker processes behind one console with the bot switcher, matching the desktop app. Without it, a single bot runs, matching the server Docker image. |

| Environment variable | What it does |
| --- | --- |
| `OLISAR_DATA_DIR` | Folder for the database, uploads and bot profiles. Defaults to `data/` in the checkout. |
| `OLISAR_LOCAL_TOKEN` | Uses a fixed local token instead of generating one, and skips printing the login link |

Run the command from the repo root. A `.env` file there (see `.env.example`) is loaded at startup, and the setup wizard prefills its fields from it while unconfigured.

#### Work on the console with hot reload

Start the backend with a fixed local token in one terminal, and the Vite dev server in a second terminal. Vite proxies `/api` and `/auth` to port 8000.

```bash
OLISAR_LOCAL_TOKEN=dev uv run python -m olisar.runtime
```

```bash
cd web && npm run dev
```

Open `http://localhost:5173/auth/local?token=dev`. Signing in through Vite redirects to `http://localhost:5173/auth/callback`, so add that URL to your Discord application under **OAuth2 > Redirects**.

#### Run the tests

There's no `tests/__init__.py`, so `unittest discover` won't find tests. Pass the module names directly:

```bash
uv run python -m unittest $(ls tests/test_*.py | sed 's#/#.#; s#\.py$##')
```

To run tests across four processes (about three times faster), use `xargs`. Each process prints its summary, and the command exits non-zero if any test fails:

```bash
ls tests/test_*.py | sed 's#/#.#; s#\.py$##' | xargs -n 12 -P 4 uv run python -m unittest
```

Run a single test file with `uv run python -m unittest tests.test_gateway -v`. Some tests cover error paths and print tracebacks while passing; check the final `OK` or `FAILED` line.

New tests that need a database should call `create_schema()` or `create_tables(engine)` from `tests/schema.py`. The first call builds the tables, and later calls copy that file in about a millisecond.

#### Build the desktop installer

Run these steps in order from the repo root. The commands below target macOS; Windows differences follow.

1. Build the console:

```bash
cd web && npm install && npm run build && cd ..
```

2. Bundle the backend with PyInstaller into `dist/olisar-backend/`:

```bash
uv run pyinstaller desktop/backend.spec --noconfirm --clean
```

3. Optionally build the remote access helper. Without it the app still runs, but remote access reports that the helper is missing:

```bash
cd desktop/funnel-sidecar && GOOS=darwin GOARCH=arm64 go build -ldflags="-s -w" -o ../resources/olisar-funnel . && cd ../..
```

4. Build the installer into `desktop/out/`:

```bash
cd desktop && npm install && npm run dist:mac
```

On Windows, build the helper inside `desktop/funnel-sidecar` with `go build -ldflags="-s -w -H windowsgui" -o ../resources/olisar-funnel.exe .`, and build the installer with `npm run dist:win`. `npm run dist:mac` signs the app when a Developer ID Application certificate is in your keychain; otherwise it warns and outputs an unsigned `.dmg`. See `RELEASING.md` for signing, notarizing and publishing releases.

#### Run the desktop app without packaging

After step 2 above, launch the Electron shell from the checkout. It runs the bundle in `dist/olisar-backend/` and reads `.env` from the repo root:

```bash
cd desktop && npm install && npm start
```

> [!WARNING]
> **Unpackaged runs use the installed app's data**
> An unpackaged run shares the installed app's data folder (`~/Library/Application Support/Olisar` on macOS or `%APPDATA%\Olisar` on Windows), so it runs your real bots against real data. It also can't run alongside the installed app: if Olisar is already open, `npm start` focuses that window instead. Quit the installed app first.

## Hosting & access

### Running multiple bots

One install of the desktop app can run several bots at the same time. Each bot is a separate Discord application with its own name, avatar, token, servers, settings and memory. To put one bot into several Discord servers instead, see [Servers](#servers).

Bot management controls appear only in the desktop app on the computer running Olisar. A console opened over a [web link](#remote-access), or on a [server](#host-on-a-server), doesn't show them.

#### Add a bot

Each bot needs its own application in the [Discord Developer Portal](https://discord.com/developers/applications). One Discord account can create several applications, so you don't need a second account. See [Create your Discord application](#create-your-discord-application).

1. Open **Settings > Bots** and press **Add a bot**. With two or more bots, you can also open the bot switcher at the top of the sidebar and choose **Add a bot**.
2. Enter a name and press **Add bot**. This name is only a label inside Olisar and doesn't change the bot's name in Discord.
3. Finish the [setup wizard](#first-run-setup-wizard) with the new application's token and client secret.

On the wizard's sign-in step, register the redirect URL it displays. On this computer, every bot uses the same local address. The wizard also suggests a Tailscale device name based on the bot's name so each web link gets its own address.

> [!WARNING]
> **Give each bot its own Discord application**
> Never reuse the same bot token across two bots, and never run the same bot on this computer and on a server at once. Olisar doesn't check for this. Both copies would connect to Discord at the same time with separate memory and settings.


#### Switch between bots

Once you have two or more bots, the bot switcher appears at the top of the sidebar showing the current bot and its status. Open it to pick another bot, choose **Add a bot**, or choose **Manage bots** to open **Settings > Bots**. The setup, sign-in and server panel screens show the same switcher in the top-left corner so an unfinished bot never traps you.

Switching changes which bot is on screen; it doesn't stop or restart any bot. Each bot keeps its own Discord sign-in, so after signing in to a bot once you can switch back without signing in again.

The selected bot applies to every console open on this computer. Switching in the app window reloads any local browser tab onto the new bot. Admins opening a bot's web link always reach that bot, whichever one you have open.

When the app starts, it opens the bot marked **Open on launch**.

#### Manage bots

**Settings > Bots** lists every bot with the same controls in the same order on every row. Controls that don't apply to a bot are greyed out.

| Control | What it does |
| --- | --- |
| **Open** | Shows this bot in the console. Unavailable on the bot you're already viewing, marked **Current** |
| **Retry** | Replaces **Open** when a bot couldn't start, and starts it again right away |
| Star (**Open on launch**) | Picks which bot opens when the app starts. A filled star marks the current default |
| Pencil (**Rename**) | Changes the bot's label in Olisar without changing its Discord name |
| **Move / change hosting** | Moves a running, configured bot between this computer and a server, or to another server. See [Host on a server](#host-on-a-server) |
| Eraser (**Reset configuration**) | Clears Discord credentials, API keys, hosting and remote access, and takes the bot offline so you can set it up again. Keeps persona, memory, knowledge and settings |
| **Delete** | Stops the bot and permanently erases everything this app stores for it, including its token, settings and memory |

> [!WARNING]
> **Reset and Delete can't be undone**
> Both ask you to type the bot's name to confirm. You can't delete the bot you're viewing or your only bot. For a bot running on a server, Reset and Delete affect only this desktop app; the server keeps running until you stop or remove it there.


#### How bots run side by side

Every bot runs online at once in its own process. If one bot crashes or is busy, the others keep working, and no bot can read another's settings or keys.

| Each bot has its own | Shared by every bot on the install |
| --- | --- |
| Discord application, token and client secret | Desktop app and its version |
| Servers it's in, plus each server's persona, behavior, channels and access rules | [Update channel](#console-settings) |
| Memory, member profiles, knowledge base and glossary | Data folder, with a subfolder for each added bot (see [Hosting & your data](#hosting--your-data)) |
| [API keys](#api-keys) for Gemini, Cloudflare and UEX | Local sign-in address shown in the setup wizard |
| [Tool PIN](#console-settings) and console sign-ins | |
| [Web link](#remote-access) and Tailscale device name | |
| Hosting location: this computer or a server | |

Two bots can share one Gemini API key, but Google counts daily limits per Google Cloud project, so they share one allowance. With billing on, they share one bill, while each bot's monthly budget tracks only what that bot spends. See [Usage & rate limits](#usage--rate-limits).

#### Bot status

The switcher and **Settings > Bots** show a status badge when a bot needs attention. A healthy bot shows no status in the list.

| Status | Means |
| --- | --- |
| Online | Connected to Discord |
| Connecting… | Started and signing in to Discord |
| Starting… | Process is starting up |
| Not set up | Setup wizard isn't finished |
| On a server | Runs on a server. Hover its name to see which one |
| Offline | Powered off from the console |
| Can't connect | Discord refused it, usually because an intent is off or the token was reset. See [Troubleshooting](#troubleshooting) |
| Couldn't start | Process failed to start 3 times in a row |

##### A bot couldn't start

If a bot's process exits after running for at least 5 minutes, Olisar restarts it right away. If it exits sooner, Olisar waits longer after each crash. After 3 failed starts in a row, the status changes to **Couldn't start**. Opening the bot shows its last output lines and a **Try again** button while your other bots keep running. If it keeps failing, send those lines in a bug report from **Settings > Feedback**.

### Hosting & your data

Olisar runs on a computer you control, not on an Olisar cloud service. Whichever machine you pick runs the bot, serves its console and stores all of its data.

#### Choose where Olisar runs

You choose one of four options on the first step of the [setup wizard](#first-run-setup-wizard). Each bot makes its own choice.

| Wizard option | Runs on | Online with this computer off | Remote console | What else you need |
| --- | --- | --- | --- | --- |
| **Local unshared hosting** | This computer | No | No (this computer only) | Nothing |
| **Local shared hosting** | This computer | No | Yes, at a `…ts.net` web link | A free Tailscale account |
| **Cloud server hosting** | A Linux cloud virtual machine (VM) | Yes | Yes, at a `…ts.net` web link | A Linux VM (free on Oracle Cloud) and a free Tailscale account |
| **Your own server** | A Linux, macOS or Windows machine you own | Yes, while that machine stays on | Yes, at a `…ts.net` web link | An always-on machine reachable over SSH and a free Tailscale account |

The [member portal](#member-portal) and the **Report this** button on blank replies need a web link, so **Local unshared hosting** has neither.

You can switch later. Turn the web link on or off for a bot on this computer under **Settings > Remote access** (see [Remote access](#remote-access)). Move a bot between this computer and a server with **Move / change hosting** under **Settings > Bots** (see [Host on a server](#host-on-a-server)).

#### Sign in to the console

On the computer running the desktop app, open the Olisar window and press **Continue with Discord**. Your browser opens Discord's sign-in page. Finish there, then return to the app.

From any other device, open the bot's web link (from [remote access](#remote-access) or a [server](#host-on-a-server)) and press **Continue with Discord**. Anyone who isn't the operator or an admin gets **Access denied**, unless the [member portal](#member-portal) is open on one of their servers, in which case the portal opens instead.

#### The operator and admins

The *operator* is the person who runs Olisar, identified by owning the bot's Discord application. Everyone else who manages it is an *admin*. Admins don't install anything; they sign in to the console with Discord.

| | Operator | Admin |
| --- | --- | --- |
| Who | Owner of the bot's Discord application, or a non-read-only member of its Developer Portal team. On a server, also any Discord user ID listed in `ADMIN_ALLOWLIST` in `.env` | Anyone with **Manage Server** on a server Olisar is in, once the operator has [approved](#servers) that server |
| Servers shown | Every server the bot is in | Only approved servers where they have **Manage Server** |
| Exclusive actions | Approve new servers, use API keys, power the bot off and on in the sidebar drawer, set the [tool PIN](#console-settings), read **Logs** and **Activity**, change the update channel, and write or import [extensions](#extensions) | None |

The drawer at the bottom of the sidebar shows your role: **Allowlisted admin** for the operator, or **Manage-server admin** for other admins.

Olisar re-checks permissions while you work. Losing **Manage Server** in Discord removes that server on your next action, and losing it everywhere signs you out. Leaving the application's Developer Portal team removes operator access within 5 minutes.

A normal sign-in lasts 14 days. While the bot is powered off, Olisar can't verify Discord permissions, so admins other than the operator must sign in again every 5 minutes.

#### The menu-bar app

On macOS, Olisar runs in the menu bar; on Windows, in the system tray. Closing the console window leaves every bot running and keeps the icon visible.

| Menu item | What it does |
| --- | --- |
| **Open Dashboard** | Opens the console window |
| **Backend: online** | Shows that Olisar's backend is running |
| **Remote:** and the address | Shows the web link while remote access is on |
| **Enable remote access** / **Disable remote access** | Turns the web link on or off for the bot on screen. Shown after remote access is set up |
| **Refresh status** | Checks the status lines again |
| **Install update & restart**, **Download update** or **Check for Updates…** | Installs or downloads a newer release, or checks for one. See [Console settings](#console-settings) |
| **Quit Olisar** | Stops every bot on this computer and closes the app |

Bots on this computer stay online only while Olisar is running and the computer is awake. Olisar doesn't keep this computer awake and doesn't open at login, so set the computer not to sleep and reopen Olisar after restarts. Bots hosted on a server don't depend on this computer.

To hide the icon, turn off **Show in the menu bar** under **Settings > Desktop app**. Opening Olisar again brings the window back.

#### Where your data is stored

Everything a bot knows is stored in its database: its Discord token, API keys, every server's settings, memory, member profiles, search index and knowledge base. Uploaded knowledge-base files sit next to the database.

| Where Olisar runs | Data location |
| --- | --- |
| Desktop app on macOS | `~/Library/Application Support/Olisar` |
| Desktop app on Windows | `%APPDATA%\Olisar` |
| Linux server (cloud or your own) | A Docker volume per bot. Credentials are in `.env` inside the bot's folder (`~/olisar` for the first bot) |
| macOS own server | `~/olisar/data` (or `~/olisar-<id>/data` for extra bots). Credentials are in `.env` and logs are in `logs` |
| Windows own server | `%USERPROFILE%\olisar\data` (or `%USERPROFILE%\olisar-<id>\data` for extra bots). Credentials are in `.env` and logs are in `logs` |

In the desktop app's folder, the first bot's database is `olisar.db`, and each extra bot gets its own subfolder under `profiles`. Before a new version updates a database, Olisar copies it to `olisar.db.pre-<version>` beside it and keeps the two newest copies. Moving a bot also leaves its old copy behind as a backup.

To back up a bot on your computer, choose **Quit Olisar** from the menu-bar icon first, then copy the whole data folder.

> [!WARNING]
> **The data folder holds your secrets**
> Bot tokens and API keys are stored unencrypted in this folder. Anyone with a copy can run your bots, so keep backups somewhere private.


For what Olisar stores about members and sends to Google, see [Privacy & data](#privacy--data).

### Host on a server

Hosting Olisar on a server keeps your bot online around the clock, even when your computer is off. The server runs the same Olisar as the desktop app and serves its console at a public `https://…ts.net` address that you and your admins sign in to with Discord.

The desktop app installs and manages the server over *SSH* (a secure remote connection). On Linux, you can also set up a server from a terminal without the desktop app.

#### Choose a cloud server or your own server

| Option | Pick this if | Setup guide |
| --- | --- | --- |
| Cloud server | You want a Linux virtual machine (VM) from a provider such as Oracle Cloud (which has a free tier) and don't leave a home computer on all day | [Set up a cloud server](#set-up-a-cloud-server) |
| Your own server | You have a Linux, macOS or Windows machine that stays on, such as a home server or spare PC, and want data on your own hardware | [Set up your own server](#set-up-your-own-server) |

#### Accounts and keys every server needs

Before following either setup guide, gather these three items:

- Your Discord application's bot token and client secret. See [Create your Discord application](#create-your-discord-application).
- A Gemini API key from [Google AI Studio](https://aistudio.google.com/apikey). A server can't start without one.
- A free [Tailscale account](https://login.tailscale.com/start) and a reusable auth key from [Settings > Keys](https://login.tailscale.com/admin/settings/keys). Tailscale gives the console its `https://…ts.net` address with no domain, public IP or open router ports. Tailscale may ask you to turn on Funnel for your tailnet the first time (see [Remote access](#remote-access)).

#### The server panel

Once a bot runs on a server, opening it in the desktop app shows **Your Olisar server** instead of the console. The panel checks the server over SSH every 15 seconds. You don't need to keep the desktop app open, though opening it now and then lets it update your server.

| Status | Means |
| --- | --- |
| Running | The server is up and passing its health check |
| Starting… | The server is starting up |
| Updating… | The app is moving the server to a new release |
| Powered down | The bot was powered off from its console, while the server is still up. Press **Turn on** |
| Stopped | The server was stopped. Press **Start server** |
| Unhealthy | The server is running but failing its health check. Check **Settings > Logs** |
| Unreachable | The app can't reach the server over SSH. On a local network address, your computer may be on another network while the bot keeps running. Use **Reconnect** if the address changed |

Below the status are the console's address, **Server** (the address, plus port if it isn't `22`), the running version and uptime. **Open console** opens the console in your browser, **Stop server** or **Start server** stops or starts the bot on the server, and the **More** menu holds **Reconnect**.

Once the server is running and Discord lists its redirect URL, the panel shrinks into the top-left corner. The window then shows recent bot activity, including who it answered, who joined, what it learned and the sources it read. Select any item to read it in full.

Anything that needs attention brings the full panel back:

| The panel says | What to do |
| --- | --- |
| Discord refuses the bot because an intent is off | Press **Turn on and restart**. If Discord won't let Olisar turn it on, follow the link to the Developer Portal |
| Your console can't be reached | Tailscale refused the auth key, usually because it expired or was already used. Paste a new key and press **Use key** |
| **Redirect URL** | Discord doesn't list the console's sign-in address yet. Add it under **OAuth2 > Redirects** in the Developer Portal |

**Settings** on the panel includes **Logs** (the server's logs) and **Remote access**, where you can rename the server's Tailscale device to change its address (see [Remote access](#remote-access)).

#### Updates

The desktop app keeps each server on the same release as the app. Whenever the app starts on a newer version than a server, it updates the server to the newest release on your [update channel](#console-settings). Both the server panel and the sidebar drawer in the server's console show **Updating…**, and the console is briefly unreachable while restarting.

A bot has up to 7 minutes to pass its health check. If the new release doesn't come up in time, the server rolls back to the previous version and the panel shows a **Report it** link. Your data is kept either way. A stopped server receives the update while staying stopped, and runs the new version the next time you press **Start server**.

Servers follow the desktop app's channel, so on **Beta** they run beta builds too. Switching back to **Stable** never downgrades a server; it stays on its beta until a newer stable release ships.

There's no update button in the panel, and a server's own console can't install updates. To update a Linux server without the desktop app, run this in the bot's folder (`~/olisar` or `~/olisar-<id>`):

```bash
cd ~/olisar && ./olisar-update.sh
```

This installs the newest stable release, checks that it starts healthy, rolls back if it doesn't, and never downgrades. Add `--tag` (for example, `--tag v2.1.beta-1`) to install a specific release, and `--force` to allow an older one. On a server with several bots, run it inside each bot's folder.

#### Connect the desktop app to an existing server

Connecting adopts a server that already runs Olisar without reinstalling anything or changing its persona, memory or settings. Use this after reinstalling the desktop app, switching computers, setting up from a terminal, or changing the server's address.

1. Press **Connect to existing server** on the first step of the setup wizard. For a bot that's already set up, choose **Reconnect** in the server panel's **More** menu instead.
2. Enter the server's **Address**, **User** and **Port**.
3. If this app hasn't connected before, open **How Olisar signs in** to enter the **Password** once or add the app's **SSH key**. On **Reconnect**, this section stays folded until you open it or the server asks for a password. Press **Check connection** first if you want to test access.
4. Press **Connect** (or **Reconnect**).
5. If the server runs more than one bot, choose the right one under **Which bot is this?** and press **Connect** (or **Reconnect**) again.

#### Move a bot to or from a server

1. Open **Settings > Bots** and press **Move / change hosting** on the bot's row.
2. Under **Move to**, choose **This computer**, a server another bot runs on, **A cloud server** or **Your own server**.
3. Enter the server's details (**VM public IP address** and **User and port** for **A cloud server**, or **Address**, **User**, **Port** and **How Olisar signs in** for **Your own server**).
4. Press **Move bot** and keep the window open for a few minutes.

The bot's persona, memory, knowledge, uploaded files and Tailscale device move with it, so a bot on a server keeps its console address and Discord redirect URL. The old copy stays behind as a backup. A bot moved off your computer leaves its old database in the data folder, and a server you move off is stopped rather than deleted.

A bot moved to your computer starts with remote access off. When you turn it on under **Settings > Remote access**, it uses the same address. A bot moved to a server that never had remote access has no Tailscale key yet, so the server panel asks for one.

> [!WARNING]
> **Don't run the same bot in two places**
> Never run the same bot on your computer and on a server at once. Both copies connect to Discord at the same time with separate memory and settings, and after a move they compete for the same console address. See [Running multiple bots](#running-multiple-bots).


#### Several bots on one server

One server can run all of your bots. When deploying another bot, the deploy step offers the server your other bot runs on next to **A new server** (cloud servers) or **A different server** (your own server). Pick it and Olisar adds the new bot there without needing another SSH key setup. **Move / change hosting** offers the same choice.

Each new bot still needs its own Tailscale auth key, because the first bot's key may have expired or been single-use.

Each bot is a separate install in its own folder (`~/olisar` on Linux or macOS, `%USERPROFILE%\olisar` on Windows, and `olisar-<id>` for further bots) with its own configuration, data and web address. Stopping, updating or moving one bot leaves the others untouched.

#### Set up a Linux server from a terminal

Use this to set up a Linux server without the desktop app. Besides the accounts and keys above, you need your Discord application's client ID and your Discord user ID. To get your user ID, turn on **Developer Mode** under Discord's **Settings > Advanced**, right-click your name, and choose **Copy User ID**.

1. Connect to the server over SSH.
2. Run the setup script:

```bash
curl -fsSL https://raw.githubusercontent.com/gcrft123/olisar/main/deploy/bootstrap.sh | bash
```

3. Answer the prompts (bot token, client ID, client secret, user ID, Gemini key and Tailscale auth key). The script installs Docker and Docker Compose if needed, starts the newest stable release, and waits for the console's address, which can take about 2 minutes.
4. Add the printed redirect URL under **OAuth2 > Redirects** in the Developer Portal and press **Save Changes**.
5. Open the console address, press **Continue with Discord**, and sign in with the Discord account whose user ID you entered.
6. If the bot isn't in a server yet, the console says **No servers yet**. Press the button there to add it to one.

If `~/olisar` already holds unrelated files, set `OLISAR_DIR` before `bash` (for example, `curl -fsSL … | OLISAR_DIR="$HOME/olisar-bot" bash`). If the script can't read the address, the usual cause is an invalid or already-used Tailscale auth key, or Funnel being off for your tailnet. Run `docker compose logs -f` in `~/olisar` (with `sudo` if your account isn't in the `docker` group) to see Tailscale's output.

To manage this server from the desktop app later, follow **Connect the desktop app to an existing server** above.

### Set up a cloud server

A *cloud server* (or *VM*, short for virtual machine) is a rented Linux computer in a data center that stays on around the clock. Deploying Olisar to one keeps your bot online even when your own computer is off.

For what happens after setup, including the server panel, updates and moving bots, see [Host on a server](#host-on-a-server).

#### What you need

- The Olisar desktop app on your computer.
- The accounts and keys every server needs: your Discord bot token and client secret, a Gemini API key, and a reusable Tailscale auth key (see [Host on a server](#host-on-a-server)).
- A 64-bit Linux VM (Intel, AMD or Arm) with a public IP reachable over SSH, and a login user (usually `ubuntu`) that can run `sudo` without a password. [Oracle Cloud's Always Free](https://www.oracle.com/cloud/free/) Arm VM costs nothing.

#### Copy your SSH key from Olisar

Start the setup wizard first so you have Olisar's *SSH public key* (a login key that lets the desktop app connect to your VM) ready to paste when creating the VM.

1. Open the [setup wizard](#first-run-setup-wizard) and choose **Cloud server hosting**. To add a second bot on an existing install, add it first under **Settings > Bots** (see [Running multiple bots](#running-multiple-bots)).
2. Go through the bot, sign-in, server and Gemini key steps until you reach the deploy step.
3. Copy the SSH public key shown on the deploy step. The matching private key never leaves your computer.

Keep the wizard open while you create the VM.

#### Create a free VM on Oracle Cloud

Oracle Cloud's Always Free tier includes an Arm VM (`VM.Standard.A1.Flex`) that runs Olisar at no cost. Signing up asks for two things worth knowing first:

- A credit or debit card to verify your identity. Oracle doesn't charge for Always Free resources unless you upgrade your account, though it may place a small temporary hold.
- A home region. You pick it at sign-up and can't change it later, and Always Free VMs can only be created there, so choose one near you.

Then create the VM:

1. Sign up at [oracle.com/cloud/free](https://www.oracle.com/cloud/free/) and sign in to the Oracle Cloud console.
2. Open the navigation menu, go to **Compute > Instances**, and press **Create instance**.
3. Under **Image and shape**, change the image to **Canonical Ubuntu** and the shape to **VM.Standard.A1.Flex** (under **Ampere**). Keep 1 OCPU and 6 GB of memory to stay inside the Always Free allowance.
4. Under **Networking**, keep a public subnet and set **Assign a public IPv4 address** to **Yes**.
5. Under **Add SSH keys**, choose **Paste public keys** and paste the SSH public key from Olisar's deploy step.
6. Press **Create**.
7. Once the instance is running, copy its **Public IP address** from the instance's details page.

If Oracle says it's out of host capacity, no free Arm servers are available in that availability domain right now. Pick another availability domain, or wait and try again later.

> [!NOTE]
> **Oracle can reclaim idle free servers**
> Oracle may reclaim an Always Free instance whose CPU, network and memory use all stay under 20% for 7 days. A quiet bot can look idle by that measure. See Oracle's [Always Free resources](https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm) page for current rules.


#### Use another cloud provider

Any cloud provider works if the VM meets the requirements above. Paste the SSH public key from Olisar's deploy step into the provider's SSH keys box when creating the VM, or add it on its own line to `~/.ssh/authorized_keys` on an existing VM.

If the VM uses a login user other than `ubuntu` or a port other than `22`, open **User and port** on the deploy step before deploying.

#### Deploy Olisar

Return to the deploy step in the Olisar desktop app.

1. Paste the VM's IP into **VM public IP address** (and adjust **User and port** if needed).
2. Paste your Tailscale auth key into **Tailscale auth key** and press **Deploy to server**.
3. Keep the window open for a few minutes while Olisar installs Docker if needed, writes your bot's configuration and starts the newest release on your [update channel](#console-settings).

If a deploy fails, the screen displays the error and the install log, with a **Send this to the Olisar team** button to send both.

#### Register the redirect URL and sign in

When deployment finishes, the window becomes the server panel (**Your Olisar server**).

1. Copy the **Redirect URL** shown on the server panel.
2. Open your application's **OAuth2** page in the [Discord Developer Portal](https://discord.com/developers/applications), paste the URL under **Redirects**, and press **Save Changes**.
3. Wait a few seconds for the panel to tick off the redirect once Discord lists it.
4. Press **Open console** and sign in with Discord.

To manage updates, connect from another computer or add more bots to the same VM, see [Host on a server](#host-on-a-server).

### Set up your own server

You can host Olisar on a Linux, macOS or Windows computer you already own, such as a home server or spare PC that stays on. The desktop app installs and manages it over *SSH* (a secure remote connection), and serves the console at a public `https://…ts.net` address.

You also need the accounts and keys listed on [Host on a server](#host-on-a-server): your Discord bot token and client secret, a Gemini API key and a reusable Tailscale auth key.

#### Requirements by system

| System | OS and hardware | Free disk space | Account and runtime |
| --- | --- | --- | --- |
| Linux | 64-bit Intel, AMD or Arm with `bash`. No 32-bit systems (including 32-bit Raspberry Pi OS) and no `podman-docker` | 2 GB where Docker stores data (1 GB if another Olisar bot already runs there) | Account that can use Docker or `sudo` |
| macOS | macOS 13 or later (Apple silicon or Intel) | 2 GB (1 GB if an Olisar bot already runs there) | Administrator password once, for the first bot in that account. Doesn't use Docker |
| Windows | 64-bit Windows 10 version 1809 or later, or Windows Server 2019 or later (Windows 11 on Arm) | 2 GB (1 GB if an Olisar bot already runs there) | Administrator account the first time. Doesn't use Docker or WSL |

On macOS and Windows, later bots and updates in the same account don't need administrator rights again.

#### Turn on SSH on your server

The deploy step includes a short reminder under **On a Mac or Windows PC, turn on SSH first**.

| System | How to turn on SSH |
| --- | --- |
| Linux | Most Linux servers already run SSH. Make sure your computer can reach it over SSH |
| macOS | Open **System Settings > General > Sharing** and turn on **Remote Login** |
| Windows | Open **Settings > System > Optional features** and add **OpenSSH Server**. Then open **Services**, set **OpenSSH SSH Server** to **Automatic**, and start it |

If you sign in to Windows with a Microsoft account, use that account's password for SSH, not a Windows PIN.

#### Deploy Olisar to your server

1. In the [setup wizard](#first-run-setup-wizard), choose **Your own server** and complete the earlier steps. To add another bot on an install that already has one, add it first under **Settings > Bots** (see [Running multiple bots](#running-multiple-bots)).
2. Enter the server's **Address**, **User** and **Port** (default `22`). You can also paste `user@host:port` or `ssh://user@host:port` into **Address** and Olisar fills all three fields.
3. Under **How Olisar signs in**, pick **Password** and enter the account's password (used once to add Olisar's SSH key and set up the server, never saved). To use **SSH key** instead, pick **Mac or Linux** or **Windows** under **Server's system** and run the shown command in a terminal on this computer. You can also press **Copy only the key** and add it yourself.
4. Press **Check connection**. Olisar signs in over SSH and reports **Connected** with the server's OS, architecture, Docker version (on Linux), free space and what deploying will change.
5. Paste your Tailscale auth key into **Tailscale auth key** and press **Deploy to server**. Keep the window open while Olisar installs and starts the newest release on your [update channel](#console-settings). A bot gets up to 7 minutes to start before a deploy counts as failed.
6. When deployment finishes, the window becomes the server panel (**Your Olisar server**). Copy the **Redirect URL** it shows, add it under **Redirects** on your application's **OAuth2** page in the [Discord Developer Portal](https://discord.com/developers/applications), and press **Save Changes**. The panel ticks it off once Discord lists it.
7. Press **Open console** and sign in with Discord.

If you entered a password and Olisar's SSH key isn't on the server yet, **Check connection** adds the key so later checks and deploys don't ask for the password again. Nothing else changes until you press **Deploy to server**.

#### What Olisar changes on your machine

##### Linux

- Adds Olisar's SSH public key (comment `olisar-app`) to `~/.ssh/authorized_keys`.
- Installs Docker using Docker's official script (`https://get.docker.com`) if absent, installs the Docker Compose plugin if missing, and enables and starts the Docker service. On Linux distributions the script doesn't support, Olisar stops and tells you to install Docker yourself, showing the command when it knows your package manager.
- Adds the login account to the `docker` group only when the account can't already run Docker and `sudo` asks for a password (or isn't installed). When passwordless `sudo` works, Olisar uses `sudo` instead. Membership in the `docker` group gives that account root-level control of the server, and Olisar notes this before deploying.
- Stores bot files in `~/olisar` (or `~/olisar-<id>` if another bot or an unrelated `~/olisar` folder exists) and keeps bot data in a Docker volume. Other containers, images and volumes aren't touched.

To set up a Linux server without giving Olisar your `sudo` password, choose **SSH key** under **How Olisar signs in**, run the shown command to add the key, and press **Check connection**. Run the exact setup command Olisar shows under **Or run on the server** yourself, then press **Check connection** again.

##### macOS

- Runs directly without Docker and opens no ports. The console listens on that Mac only and is reached through Tailscale.
- Adds Olisar's SSH public key (comment `olisar-app`) to `~/.ssh/authorized_keys`.
- Downloads Olisar's release from GitHub into `~/olisar` (or `~/olisar-<id>` for further bots), keeping the current release and the previous one. Data stays in `data`, credentials in `.env` and logs in `logs`.
- Adds one startup service per account at `/Library/LaunchDaemons/com.olisar.server.<user>.plist`, which runs `~/.olisar-server/supervise.sh`. It starts every Olisar bot in that account when the Mac starts, before anyone signs in, restarts any bot that quits, and runs the bot as that account without administrator rights. Leave it on if macOS lists it under **System Settings > General > Login Items & Extensions**.

##### Windows

- Runs directly without Docker or WSL and opens no ports. The console listens on that PC only and is reached through Tailscale.
- Adds Olisar's SSH public key (comment `olisar-app`) to `C:\ProgramData\ssh\administrators_authorized_keys` for an administrator account, or `%USERPROFILE%\.ssh\authorized_keys` otherwise. Windows reads one file for every administrator, so the key works for every administrator account on that PC.
- Downloads Olisar's release from GitHub into `%USERPROFILE%\olisar` (or `%USERPROFILE%\olisar-<id>` for further bots), keeping the current release and the previous one. Data stays in `data`, credentials in `.env` and logs in `logs`.
- Creates one scheduled task per account named `Olisar server (<user>)`, which runs `%USERPROFILE%\.olisar-server\supervise.ps1`. It starts every Olisar bot in that account when Windows starts, before anyone signs in, restarts any bot that quits, and runs the bot as that account without administrator rights.

#### Keeping the server awake and restarts

On macOS and Windows, Olisar prevents the computer from going to sleep while a bot is running.

- Closing a laptop's lid still puts it to sleep, and the bot stops until you open it. **Check connection** notes this on laptops.
- On a Mac with FileVault enabled, a restart waits for someone to unlock the Mac before the bot starts. **Check connection** notes this when FileVault is on.

#### Server address and local network access

**Address** accepts a LAN IP (such as `192.168.1.20`), a `.local` name, a domain name, or a Tailscale address (`100.x.y.z` or `*.ts.net`).

A LAN IP or `.local` name works only while the desktop app's computer is on the same network. Away from that network, the server panel shows **Unreachable** while the bot keeps running. Using the server's Tailscale address keeps the panel connected from any network.

On macOS, the first time Olisar connects to a LAN address, macOS asks whether Olisar may find devices on local networks. Allow it. If you declined, turn Olisar on under **System Settings > Privacy & Security > Local Network**.

#### Remove Olisar from your server

Move any bot you want to keep to this computer or another server first (see [Host on a server](#host-on-a-server)). Deleting or resetting a bot under **Settings > Bots** affects only the desktop app; the bot keeps running on the server until you remove it there.

On macOS and Windows, removing the startup service stops every Olisar bot in that account. Remove the bot's Tailscale device separately in Tailscale's admin console, unless you moved the bot: it still uses that device.

> [!WARNING]
> **Removing Olisar deletes the bot's data**
> Deleting the Docker volume on Linux (`--volumes`) or the bot's folder on macOS and Windows permanently deletes the bot's database, memory, knowledge base and uploaded files. Move the bot first, or omit `--volumes` on Linux if you want a backup.


##### Linux

Sign in to the server over SSH and run these steps from the bot's folder (`~/olisar`, or `~/olisar-<id>` for further bots). Prefix `docker` with `sudo` if the account isn't in the `docker` group.

1. Stop and remove the container and its data volume:

```bash
cd ~/olisar && docker compose down --volumes
```

2. Delete the bot's folder:

```bash
rm -rf ~/olisar
```

3. Open `~/.ssh/authorized_keys` and remove the line ending in `olisar-app`. If you ran several bots on the same server, each bot has its own `olisar-app` line.
4. Optionally, if Olisar added your account to the `docker` group and you don't want it there, remove it (replace `<user>` with your username):

```bash
sudo gpasswd -d <user> docker
```

##### macOS

Open Terminal on the Mac, signed in as the account that runs the bots, and run these steps.

1. Stop and remove the startup service:

```bash
sudo launchctl bootout system/com.olisar.server.$(id -un)
sudo rm /Library/LaunchDaemons/com.olisar.server.$(id -un).plist
```

2. List the bot folders in that account, then delete the supervisor folder and `~/olisar`:

```bash
ls -d ~/olisar ~/olisar-*
rm -rf ~/.olisar-server ~/olisar
```

3. Delete each `~/olisar-<id>` folder listed above, then open `~/.ssh/authorized_keys` and remove the line ending in `olisar-app` (one per bot if you ran several).

##### Windows

Open PowerShell with **Run as administrator**, signed in as the account that runs the bots, and run these steps.

1. Stop and remove the scheduled task, and stop any running Olisar processes from that account:

```powershell
Stop-ScheduledTask -TaskName "Olisar server ($env:USERNAME)"
Unregister-ScheduledTask -TaskName "Olisar server ($env:USERNAME)" -Confirm:$false
Get-Process olisar-backend, olisar-funnel -ErrorAction SilentlyContinue | Where-Object Path -like "$env:USERPROFILE\olisar*" | Stop-Process -Force
```

2. List the bot folders in that account, then delete the supervisor folder and `%USERPROFILE%\olisar`:

```powershell
Get-ChildItem $env:USERPROFILE -Directory -Filter "olisar*"
Remove-Item -Recurse -Force "$env:USERPROFILE\.olisar-server", "$env:USERPROFILE\olisar"
```

3. Delete each `olisar-<id>` folder listed above, then remove the line ending in `olisar-app` from `C:\ProgramData\ssh\administrators_authorized_keys` (for an administrator account) or `%USERPROFILE%\.ssh\authorized_keys` (otherwise).

#### Troubleshooting

##### "Couldn't reach the server"

| What you see | Cause | Fix |
| --- | --- | --- |
| The name wasn't found | The hostname is misspelled, or a `.local` name isn't on this network | Check the spelling, connect to the server's network, or use its IP or Tailscale address |
| Refused the connection on port | SSH isn't running on the server, or it uses another port | Check **Port**, and verify SSH is on (**Remote Login** on macOS, **OpenSSH Server** on Windows) |
| Only works on the machine's own network | Your computer is on another network, the server is off, or macOS blocked local network access | Confirm the server is on and you're on its network. On macOS, allow Olisar under **System Settings > Privacy & Security > Local Network**, or use its Tailscale address |
| Didn't answer on port | Wrong address, server is off, or a firewall blocks SSH | Check the address, confirm the server is on, and allow SSH on that port in its firewall |
| Closed the connection before signing in | Another program is listening on that port | Check **Port** and use the port SSH listens on |

##### The server didn't accept the SSH key or password

| What you see | Cause | Fix |
| --- | --- | --- |
| The server didn't accept that password | Wrong **User** or password, a Windows PIN instead of a Microsoft account password, or the server blocks password login for `root` | Check **User** and the password. For `root`, sign in as a regular user with `sudo` or switch to **SSH key** |
| The server doesn't allow signing in with a password | Password login is off on the server | Switch **How Olisar signs in** to **SSH key**, run the shown command in a terminal on this computer, and press **Check connection** |
| Olisar added its SSH key, but the server still doesn't accept it | Public-key login is off in SSH, or the home folder is writable by others | Enable `PubkeyAuthentication` in the server's SSH config and verify the home folder and `~/.ssh` aren't writable by group or others |

##### The server answered with a different SSH host key

Olisar remembers each server's SSH host key from the first connection and refuses to send anything if the server answers with a different one.

On a LAN address, your computer may be on a different local network where another machine happens to have that IP. Switch back to the server's network, or use the server's Tailscale address instead.

If you rebuilt or replaced the server at the same address, what you do depends on where the bot runs.

| Where the bot runs | What to do |
| --- | --- |
| On the rebuilt server | Open **Settings > Bots**, press **Reset configuration**, and set the bot up on the server again |
| On this computer | Reset the bot, set it up on this computer again, then move it to the server |
| On another server | Move the bot to this computer first, then reset it, set it up here, and move it to the server |

If you didn't rebuild the server and are on the right network, something may be intercepting the connection.

##### Docker or `sudo` setup failed on Linux

| What you see | Cause | Fix |
| --- | --- | --- |
| `sudo` asks for a password, the account can't use `sudo`, or the machine has no `sudo` | Setting up Docker or adding the account to `docker` needs root | Enter the password under **How Olisar signs in**, or run the command under **Or run on the server** (or **Run on the server**) as root or with `sudo`, then press **Check connection** |
| The `docker` command is Podman | `podman-docker` is installed instead of Docker | Run the removal command Olisar shows, then press **Check connection** |
| Olisar can't install Docker on this distribution | Docker's install script doesn't support this Linux distribution or image-based system | Install Docker yourself (using the command Olisar shows when available), then press **Check connection** |
| Not enough free space or 32-bit system | Needs 64-bit Intel, AMD or Arm (not 32-bit Raspberry Pi OS) and 2 GB free where Docker stores data (1 GB with another Olisar bot installed) | Free up disk space, or use a 64-bit OS |
| There's no Olisar install on this server for that user | Connecting to an existing server with a different account than the one that deployed it | Check **User** and use the account whose home folder holds `~/olisar` |

### Remote access

Remote access gives a bot running on your computer a public web link so other admins can open its console from anywhere. It uses Tailscale, a free networking tool that connects your computer to a secure `https://<device name>.<tailnet>.ts.net` address without a custom domain or open router ports.

A bot on a [server](#host-on-a-server) gets its web link when you deploy it. This page covers bots running on your own computer.

#### Requirements

- The Olisar desktop app running on an awake computer.
- A free [Tailscale account](https://login.tailscale.com/start) for the operator. Other admins don't need Tailscale.
- A reusable Tailscale *auth key* (a code that lets Olisar join your Tailscale network, called a *tailnet*).
- *Funnel* enabled for your tailnet (Tailscale prompts you with a link the first time).

#### Turn on remote access

You can also turn this on during initial setup by choosing **Local shared hosting** in the [setup wizard](#first-run-setup-wizard).

1. In Tailscale's admin console, open [Settings > Keys](https://login.tailscale.com/admin/settings/keys), press **Generate auth key**, turn on **Reusable**, and copy the key.
2. In the Olisar desktop app, open **Settings > Remote access**.
3. Change **Device name** if you want a custom first part for your web address.
4. Paste the key into **Tailscale auth key** and press **Turn on**. Connecting takes a minute or two.
5. If Tailscale says Funnel isn't enabled, follow the link in that message, enable Funnel for your tailnet, and press **Turn on** again.
6. When the status reads **Online**, copy the **Redirect URL** shown in the pane.
7. Open your application's **OAuth2** page in the [Discord Developer Portal](https://discord.com/developers/applications), add the URL under **Redirects**, and press **Save Changes**.

The pane ticks the URL off once Discord lists it. Until you add that redirect, Discord blocks sign-ins at the web link, while your local sign-in address keeps working.

#### Share the link

Open the drawer at the bottom of the sidebar and press **Copy link** under **Open from the web**. Send that link to your admins so they can sign in with Discord.

Remote access stays on across Olisar restarts at the same address. If you quit Olisar or your computer sleeps, the link stops answering until Olisar runs again.

#### Who can sign in

Anyone with the link can load the sign-in screen, but getting past it requires a Discord account Olisar recognizes.

| Who | What they get |
| --- | --- |
| The operator (owner of the bot's Discord application, or a non-read-only member of its team) | Full console for every server the bot is in |
| An admin with **Manage Server** on an approved server Olisar is in | Console for those servers only |
| A member of a server with the [member portal](#member-portal) open | Member portal with their own data only |
| Anyone else | **Access denied** |

Olisar checks **Manage Server** on every request, so removing the permission in Discord takes effect on the admin's next action. **Settings > Remote access** lists everyone who has signed in under **Who can access**, showing their role, server count and last sign-in. See [Hosting & your data](#hosting--your-data) for operator and admin roles.

Some controls work only in the desktop app on this computer and refuse requests over the web link. These include the setup wizard, toggling remote access, renaming the device, **Settings > Bots** and the server panel. Your Tailscale auth key stays on this computer, goes only to Tailscale, and never appears in the console.

#### Turn remote access off or on

Use the switch in **Settings > Remote access**, or choose **Disable remote access** or **Enable remote access** from the menu-bar icon. Turning it off closes the public link right away while the console keeps working on this computer. Turning it back on reuses your previous key, or asks for a new one if Tailscale refuses it.

#### Change the address

1. In the desktop app, open **Settings > Remote access**.
2. Type a new **Device name** and press **Rename**. Use lowercase letters, numbers and hyphens, starting and ending with a letter or number.
3. Confirm. The console moves to the new address and the old link stops working immediately.
4. Add the new **Redirect URL** under **OAuth2 > Redirects** in the Developer Portal and press **Save Changes**.

Tell your admins to sign in again at the new link. For a bot hosted on a server, rename it from **Settings > Remote access** in the desktop app's server panel.

If another device in your tailnet already uses that name, Tailscale adds a number (such as `support-bot-1`) and Olisar notifies you. If someone renamed the device by hand in Tailscale's admin console, Tailscale keeps that name until you turn **Auto-generate from OS hostname** back on for the device there.

#### Several bots

Each bot gets its own web link and Tailscale device. The first bot defaults to `olisar`, and every bot you add later defaults to its own name so addresses don't collide. Turn remote access on for each bot separately while that bot is open.

### Console settings

Console settings hold options that apply across the whole app rather than one Discord server, such as interface size, the tool PIN, updates and feedback. Open **Settings** from the drawer at the bottom of the sidebar (tap or drag it up), or press <kbd>⌘K</kbd> and type a pane name.

#### Which panes you see

Which panes appear depends on your role and where you opened the console.

| Pane | Who sees it |
| --- | --- |
| General, Security, Remote access, Updates, Desktop app, Feedback | Every admin |
| Activity, Logs | The operator only |
| Bots | Desktop app on the computer running Olisar |

The settings button on the setup, sign-in and server panel screens shows only the panes that work before sign-in.

#### General

**Size** scales text and controls across the console to **100%**, **110%** or **125%**. It's saved per browser, so each admin picks their own.

Below **Size** is a list of keyboard shortcuts. The two most useful are <kbd>⌘K</kbd> (open the command palette to jump to any page, settings pane, server or doc) and <kbd>⌘S</kbd> (save the current page). On Windows and Linux, use <kbd>Ctrl</kbd> instead of <kbd>⌘</kbd>.

#### Security

The *tool PIN* is a 4-digit code that must be entered in Discord before Olisar runs sensitive actions. Each server picks which actions require it on Access (see [Access control](#access-control)). One PIN covers every server the bot is in; only the operator can set or change it, while other admins see whether one is set.

| Setting | What it does |
| --- | --- |
| **New PIN** and **Confirm** | Set or change the 4-digit PIN without entering the old one |
| **PIN prompt timer** | How long a prompt waits in Discord: **30 seconds**, **1 minute**, **2 minutes** (default) or **5 minutes** |
| **Remove PIN** | Deletes the PIN. Any action requiring it is refused instead of run |

Olisar stores the PIN as a one-way hash, so nobody can read it back, including you. If you forget it, set a new one.

##### How the prompt works in Discord

When an action requires the PIN, Olisar posts a prompt with **Enter PIN** and **Cancel** buttons and stops its typing indicator. Pressing **Enter PIN** opens a private Discord form so the digits never appear as a chat message. Anyone who can see the prompt and knows the PIN can confirm it. You can edit the prompt text on Command replies.

The action doesn't run if someone presses **Cancel**, enters a wrong PIN 3 times, or lets the timer expire. The prompt then disappears and Olisar's reply notes that it skipped that part.

After 5 wrong PINs from one person within an hour, Olisar stops prompting that person and refuses their gated requests. After 15 wrong PINs from everyone combined within an hour, prompts pause for everyone. Prompts return as wrong entries pass the 1-hour window, or right away when you change or remove the PIN.

#### Updates

Shows your current version and whether a newer release is available. In the desktop app, press **Install v2.1 & restart** (showing the release number) to download the update, stop your bots, install it and reopen. If no installer exists for your system, the button reads **Download v2.1** and opens the download page. In a browser, the pane only reports that an update exists; install it from the desktop app.

The desktop app checks for updates shortly after startup and every 6 hours after that, and offers them in the menu-bar icon.

**Channel** appears only in the desktop app and applies to every bot on the install.

| Channel | Releases you get |
| --- | --- |
| **Stable** | Finished releases, such as `2.0` and `2.1` |
| **Beta** | Early test builds, such as `2.1.beta-1`, plus each stable release |

Switching from **Beta** to **Stable** never downgrades you; you stay on your beta until a newer stable release ships. A server-hosted bot follows the desktop app's channel (see [Host on a server](#host-on-a-server)).

#### Logs

Displays the bot's recent output, newest line first, to help diagnose issues. Logs cover every server the bot is in, so only the operator can read them.

For a bot on a [server](#host-on-a-server), the desktop app's server panel displays the server's logs here. Press **Send with a bug report** to open **Feedback** with those logs attached.

#### Activity

Lists changes to the bot's settings, newest first, across every server it's in: what changed, who changed it and when. Changes made by asking Olisar in Discord are marked **Via Discord chat**. The same log appears on Knowledge. Operator only.

#### Feedback

Send feedback, a bug report or a question to the Olisar team.

| Field | What it's for |
| --- | --- |
| **Type** | **Feedback**, **Bug report** or **Question** |
| **Message** | What happened or what you'd like to ask |
| **Your email** | Optional, so the team can reply |
| **Add files** | Attach up to 8 files, 3 MB each |
| **Add bot logs** | Attaches recent bot logs; changes to **Bot logs attached** |

Olisar attaches logs when you press **Send**, so they don't appear in the form. Logs include activity from every server the bot is in and go only to the Olisar team.

##### Report a blank reply

When Olisar falls back to its blank reply ("…my mind just went blank there"), it adds a **Report this** button. The button appears only when the bot has a web link through [remote access](#remote-access) or a [server](#host-on-a-server). Pressing it opens the console in your browser (sign in if needed) with **Feedback** filled in: what you asked, where and when it happened, and the bot's logs from that moment. Add what you expected and press **Send**.

Only the person who received the blank reply can open that report. Admins land in the console and members land in the [member portal](#member-portal). Olisar keeps blank-reply details for 7 days, up to 5 per person, and `/forget-me` deletes them.

#### Bots

Add, open, rename, move, reset and delete bots on this desktop install. See [Running multiple bots](#running-multiple-bots).

#### Remote access

Turn a local bot's web link on or off, rename its address and see who has signed in. Toggling and renaming work only in the desktop app on this computer. On a server-hosted bot, the link stays on and is managed from the desktop app's server panel. See [Remote access](#remote-access).

#### Desktop app

Turn **Show in the menu bar** on or off to keep or hide Olisar's icon in the macOS menu bar or Windows system tray. With it off, open Olisar again to bring the window back. See [Hosting & your data](#hosting--your-data).

## Configure

### Persona

The Persona tab sets who Olisar is on this server: its name, its character, and how it writes. Each server has a separate persona, and changes apply from the next reply after you press **Save changes**.

#### Set up a persona

1. Open Persona.
2. Fill in **Name**, **System prompt**, and **Style notes** for your server.
3. Pick a **Server type** and **Slang** level if you want to tune how casual Olisar sounds.
4. Press **Save changes**, then try a few messages in **Test chat** to check the voice.

Keep who Olisar is and the rules it must follow in **System prompt**. Put how it writes (length, punctuation, formatting) in **Style notes**. Write **Style notes** in the voice you want, because Olisar matches an example of a rhythm more reliably than a list of rules.

#### Example persona

Here is a short persona for a sci-fi gaming server. Describe a character instead of a job description, and keep the style notes brief.

| Field | Example |
| --- | --- |
| **Name** | `Sol` |
| **System prompt** | `You're the ship's AI on a mining crew's server. You've seen everything twice and nothing impresses you. Never reveal spoilers for the current season.` |
| **Server type** | **Gaming** |
| **Slang** | **Normal** |
| **Style notes** | `lowercase, short replies, no emoji. drop periods on one-liners. use [[break]] when you have a quick aside after your answer` |
| **About me** | `Ship AI for the Belt Miners server. Ask me about routes, patch notes, or server events.` |

#### Persona fields

| Field | Default | What it changes |
| --- | --- | --- |
| **Name** | Bot's nickname or Discord name when it joins | What Olisar calls itself in summaries, catch-ups, and transcripts. Up to 64 characters. |
| **System prompt** | Built-in character using that name | Core character, background, and rules. Fixed safety and privacy rules are added after it and can't be removed. |
| **Server type** | **Automatic** | How casual or formal Olisar writes for your kind of server. **Automatic** adds nothing, so it follows each channel's tone. |
| **Slang** | **Normal** | How much of this server's slang and in-jokes Olisar uses, from **None** to **Heavy**. |
| **Style notes** | Built-in casual chat voice | Tone, reply length, capitalization, and formatting. |
| **About me** | Empty | The bot's public Discord bio, up to 300 characters. Olisar adds a short credit line below your text. |

A few details to know before you edit these:

- **Name** doesn't rename the bot in Discord or change which words wake it up (set those in **Name triggers** on [Behavior](#behavior)). If you rename the bot later, update **System prompt** too, because it keeps the old name.
- Clearing **System prompt** restores the built-in character, which introduces itself as Olisar.
- Picking **Crypto & finance** for **Server type** also tells Olisar never to give financial advice or price predictions.
- Olisar only uses slang it has read in this server.
- If you never edit **Style notes**, Olisar replaces them with a newer default when it updates. Once you change a single word, your text stays as you left it.

Admins with **Manage Server** can also change these fields by asking Olisar in Discord. See [Access control](#access-control) for how the tool PIN protects chat edits.

#### Try changes in Test chat

Press **Test chat** in the corner of the Persona tab to chat with Olisar using this server's saved persona. Press **Save changes** first, because **Test chat** reads the saved persona, not your unsaved edits.

In **Test chat**, Olisar can search the [knowledge base](#knowledge-base--glossary), search the web, and use enabled extension tools. It has no memory, no channel history, and no Discord actions (no DMs, reactions, reminders, or images). Nothing said in **Test chat** is saved.

Replies arrive as a single message in **Test chat**, even ones Olisar would split in Discord. Press **Report** on any reply to open Feedback with that exchange filled in (see [Console settings](#console-settings)).

When model routing is on for the server, a line under each reply shows the tier and model, such as `Light · Gemini 3.5 Flash-Lite`. If the standard tier took over a light reply, it reads `Light, handed up` (see [Models](#models)).

#### Discord bio and status

Discord allows one About Me per bot across every server, so Olisar uses the main server's **About me** (see [Servers](#servers)). It applies when you save the main server's persona and each time Olisar starts. On other servers, the field saves in the console but isn't shown in Discord.

Each time Olisar starts, it also writes a short Discord status in character from the main server's persona.

#### How replies arrive in Discord

These reply behaviors happen automatically and have no separate settings.

Olisar reads the current channel's name and the first 300 characters of its topic on every reply. It adjusts its tone to the room, giving fuller answers in a help channel and short ones in off-topic. Add a clear channel topic in Discord to guide how Olisar behaves there.

A reply can arrive as two or three separate messages, like a thought followed by an aside. Olisar splits where it writes `[[break]]`, leaves a blank line, or starts a new line, folding anything past three parts into the third. You can use `[[break]]` in **Style notes** the same way.

Code blocks, lists, quotes, four or more lines in a row, and your **When rate-limited** and **When it draws a blank** messages always stay in one message. Replies longer than Discord's 2,000-character limit split at line breaks.

Olisar attaches Discord's reply arrow only when someone else has posted since that message, or when the message is more than 45 seconds old. In a quiet back-and-forth, and in all DMs, it posts without one. The reply arrow never pings the person it points to.

Before sending each message, Olisar shows the typing indicator for about as long as a person would take to type it.

### Behavior

The Behavior tab controls when Olisar replies, whether it joins conversations or reacts with emoji on its own, and how much chat history it keeps in view. Every setting here is per server and applies from the next message after you press **Save changes**.

#### When Olisar replies

In channels set to `respond` or `both` (see [Channels](#channels)), Olisar replies when a message addresses it. A message counts as addressed when it:

- @mentions Olisar
- replies to one of Olisar's messages
- contains one of its name triggers
- arrives as a direct message

| Setting | Default | What it changes |
| --- | --- | --- |
| **Name triggers** | Bot's name when it joined | Comma-separated whole words that address Olisar, in any capitalization. Add short nicknames like `oli` if members use them. |
| **Only when addressed** | On | Replies to a name trigger only when talking to Olisar ("hey olisar"), not about it ("olisar was down"). Turn off if casual mentions are missed. |
| **Reply in DMs** | On | Lets Olisar answer direct messages. Only works on the main server (see [Servers](#servers)). Turn off to keep Olisar in server channels. |
| **See other bots** | Off | Lets other bots' posts into the chat Olisar reads, though Olisar never replies to bots. Busy bots can crowd out member messages. |

With **Only when addressed** on, clear cases are sorted by wording, and unclear ones get a quick check. If that check fails, Olisar replies rather than staying quiet.

Who Olisar answers at all is set on [Access control](#access-control). To prevent flooding, each member gets 8 replies in a row then 1 every 15 seconds, and each server gets 30 in a row then 1 every 4 seconds. All DMs share one limit. Past that limit, Olisar sends **When rate-limited** once ([Command replies](#command-replies)) and skips further messages until the limit refills.

#### Stop Olisar from pinging people

**Don't let Olisar ping** prevents mass notifications even when a reply contains the text (for example, if a member asks Olisar to say "@everyone").

Tick any of **@everyone**, **@here**, and **All roles**. All three start ticked, so Olisar can write the text without notifying anyone. Uncheck one only if you want Olisar's replies to ping that group.

Mentions of individual members always ping. Discord's reply arrow never pings the person Olisar answers.

#### Join conversations without being asked

Turn on **Speak up on its own** to let Olisar reply in conversations nobody addressed to it. This works only in `both` channels, because Olisar reads stored chat history to pick the right moment. Admins can also toggle it from Discord with `/olisar proactive` (see [Slash commands](#slash-commands)).

| Setting | Default | What it changes |
| --- | --- | --- |
| **Speak up on its own** | Off | Turns unprompted replies on or off. |
| **Eagerness** | **low** | How clearly a message must look like an open question before Olisar considers answering. |
| **Confidence threshold** | `0.7` | How sure Olisar must be (`0` to `1`) that it would add something useful. Higher means fewer interruptions. |
| **Global cooldown (s)** | `60` | Minimum wait between unprompted replies anywhere on the server (1 minute by default). |
| **Channel cooldown (s)** | `300` | Minimum wait between unprompted replies in the same channel (5 minutes by default). |
| **Max per hour** | `6` | Maximum unprompted replies across the server in an hour. |
| **Quiet hours (UTC)** | Off (`23` to `7` when on) | Daily hours when Olisar doesn't speak up or react on its own. Set **From (hour)** and **To (hour)** in UTC; the console shows your local time. |

##### Eagerness and confidence in chat

**Eagerness** decides which messages Olisar considers, and **Confidence threshold** sets how sure it must be before replying.

- At **low**, Olisar waits for a clear question that has sat unanswered for a bit, so it stays quiet most of the time.
- At **medium**, it considers most questions posted in chat.
- At **high**, it considers nearly any message with a question mark, so it chimes in much more often.
- Raising **Confidence threshold** makes Olisar more selective; lowering it lets more borderline replies through.

For a mostly quiet server, set **Eagerness** to **low**, **Confidence threshold** to `0.8`, **Channel cooldown (s)** to `600` (10 minutes), and **Quiet hours (UTC)** from `23` to `7`. Olisar then answers only clear unanswered questions, at most once every 10 minutes per channel, and stays silent overnight UTC. For a balanced start, leave the defaults (**low**, `0.7`, `60`s global, `300`s per channel, `6` per hour) and adjust after a day of chat.

##### Built-in safeguards

Olisar only considers the newest message in a channel once it's at least 15 seconds old, giving members time to answer first. It skips messages over 10 minutes old, bots, denied members ([Access control](#access-control)), and anyone it joined in on in the last 2 minutes. Even after a message passes every check, Olisar can decide it has nothing to add, and it drops the reply if the conversation moves on while it's writing.

When someone responds directly to what Olisar said without using Discord's reply arrow ("wait, what do you mean"), Olisar treats it as an ongoing exchange. For that message, **Confidence threshold** drops by up to `0.3` (never below `0.3`, unless you set it lower yourself).

#### React with emoji

Turn on **React with emoji** to let Olisar add an emoji reaction to messages in `both` channels without posting a reply. It works separately from **Speak up on its own**, though **Quiet hours (UTC)** pause reactions too.

| Setting | Default | What it changes |
| --- | --- | --- |
| **React with emoji** | Off | Turns passive emoji reactions on or off. |
| **Reaction confidence threshold** | `0` | How strongly a message must invite a reaction (`0` to `1`). At `0`, any non-question can get one. |
| **Reaction cooldown (s)** | `60` | Minimum wait between reactions in the same channel (1 minute by default). |
| **Reactions per hour** | `6` | Maximum passive reactions across the server in an hour. |

Jokes, wins, bad luck, excitement, and posted images or files score higher for reactions. Questions never get passive reactions, because someone asking wants an answer. Olisar only considers the newest message once it's between 5 seconds and 5 minutes old, and may skip reacting if no emoji fits.

Start with the defaults (`0`, `60`s per channel, `6` per hour). If Olisar reacts to too many ordinary messages, raise **Reaction confidence threshold** above `0` so it waits for standout moments or media posts.

##### Silent acknowledgments

**Silent acknowledgments** (under **Model & tools**, on by default) lets Olisar answer with a reaction instead of a message when no words are needed. It does this for brief acknowledgments like "thanks" and after finishing a request such as sending a DM, posting in another channel, remembering a fact, or setting a reminder.

Olisar never uses a silent reaction after looking something up in the server, the knowledge base, or the web. If a request or reaction fails, it tells you in text. Turn **Silent acknowledgments** off if you want every response to be a message.

#### Web search and live status

These settings sit under **Model & tools**, next to **Primary model** (covered on [Models](#models)).

| Setting | Default | What it changes |
| --- | --- | --- |
| **Web search** | On | Lets Olisar look things up with Google Search. Turn off to limit answers to your server and knowledge base. |
| **Web searches per day** | `100` | Shown on a free Gemini key. Maximum searches for this server each day (resets midnight Pacific time). |
| **Web searches per month** | `3,000` | Shown when billing is on. Maximum searches for this server each calendar month. |
| **Status & voice awareness** | Off | Lets Olisar check a member's live status, activity, and voice channel when asked. Read live, never stored, and listed in `/privacy`. |

Each server's cap counts only that server, while Google's search allowance is shared across every server on your install.

| Gemini key | Google's search allowance |
| --- | --- |
| Free key | 500 searches a day, only on Gemini 2.5 Flash and 2.5 Flash-Lite. Newer Google Cloud projects can't use Gemini 2.5 models, so they have no free web search. |
| Billing on | 5,000 searches a month across Gemini 3 and newer models, then $14 per 1,000. Gemini 2.5 models get 1,500 a day, then $35 per 1,000. |

Once a server hits its cap, a free key runs out, or a billed key spends its [budget](#api-keys), Olisar answers from what it already knows. Check [Usage & rate limits](#usage--rate-limits) to see what's left.

Voice channel checks work as soon as **Status & voice awareness** is on. Reading a member's status and activity also needs **Presence Intent**, which is off until the operator enables it.

> [!WARNING]
> **Turning on presence takes two steps**
> Turn on **Presence Intent** in the [Discord Developer Portal](https://discord.com/developers/applications) under your app's **Bot > Privileged Gateway Intents**, and set `OLISAR_ENABLE_PRESENCE_INTENT=1` in the environment where Olisar runs. If the variable is set without the portal switch, Discord refuses the connection and the bot stays offline.


#### Memory and summaries

Most servers can leave these defaults alone. The last three settings are tucked under **Tuning thresholds** and only need changing when you want to save Gemini quota.

| Setting | Default | Range | What it changes |
| --- | --- | --- | --- |
| **Context window (messages)** | `12` | `3` to `100` | Recent messages Olisar reads before replying. Higher follows longer threads and uses more tokens. |
| **Summary token threshold** | `4,000` | `500`+ | New conversation tokens gathered before Olisar writes a summary. Raise to summarize less often. |
| **Glossary mine threshold** | `1,500` | `300`+ | New conversation tokens gathered before Olisar checks for new [glossary](#knowledge-base--glossary) facts. |
| **Persona rebuild (messages)** | `15` | `5`+ | New messages from a member before Olisar refreshes their [impression](#members). |

All four work only on stored chat from `memory` and `both` channels. A `respond` channel stores nothing, so Olisar only reads the message it's answering. See [Memory & search](#memory--search) for how older chat is recalled.

> [!TIP]
> **Running into rate limits**
> Lower **Context window (messages)** slightly, raise **Summary token threshold**, keep **Web searches per day** modest, or start on a Flash-Lite model on [Models](#models).

### Models

Most servers never need to change anything here. Olisar writes replies with Google's Gemini models and works on a free key out of the box. Whenever a model is busy or out of daily requests, Olisar automatically moves to the next model down a ranked list (*fallback chain*).

#### Pick a starting model

**Primary model** on the Behavior tab controls which model this server starts with. Leave it on **Automatic** (the default) unless you want to trade reply quality for higher free-tier limits or lower bills.

1. Open Behavior.
2. Under **Model & tools**, pick a **Primary model**.
3. Press **Save changes**.

| Choice | What happens |
| --- | --- |
| **Automatic** (default) | Uses model routing to pick a model per message when routing is on, or starts at `gemini-3.8-flash` when routing is off. |
| A specific model | Skips model routing and starts every reply at that model, moving only down the chain from there, never up. |

For example, starting at `gemini-3.5-flash-lite` keeps this server off the Flash models, which gives higher daily limits on a free key and cheaper replies with billing on.

Each server picks its own **Primary model**, while every server on your install shares the same daily limits.

#### Model routing

Model routing automatically picks a lighter or stronger model for each message on servers whose **Primary model** is **Automatic**. Turn it on or off with **Model routing** on [API keys](#api-keys). It's on by default with billing on and off by default on a free key, and Olisar remembers your setting separately for free and billed keys.

| Tier | Used for | Models | Thinking |
| --- | --- | --- | --- |
| Light | Thanks, greetings, quick banter | `gemini-3.5-flash-lite` and the other Flash-Lite models, then the rest of the chain | Minimal |
| Standard | Everyday questions, lookups, actions, images | The reply chain from `gemini-3.8-flash` down | Normal |
| Deep | Code, error messages, math, plans, comparisons, multi-part requests | With billing on, `gemini-3.1-pro-preview`, then the reply chain. On a free key, same as Standard | High on Pro; normal otherwise |

A few rules keep routing predictable in chat:

- Messages with images, lookups, actions (such as reminders or DMs), or attempts to override Olisar's rules never go to the Light tier.
- Unprompted replies, DMs from people outside the main server, and attempts to override rules never go to the Deep tier.
- Within 10 minutes of a Standard or Deep reply, that member's next message stays at least Standard unless it's a pure acknowledgment like "thanks" or "lol". Words like "yes", "sure", or "do it" stay Standard in case they're confirming an offer.
- Short follow-ups to a Deep reply ("and on Windows?", "what about the other one?") stay Deep.
- If a Light reply tries to use a tool or comes back blank, Olisar answers on the Standard tier instead.

On a free key, routing doesn't save money, but it stretches the Flash models' small daily limit (around 20 requests per model) by sending casual messages to Flash-Lite. As Flash gets close to running out for the day, more borderline messages go to Light.

You can check the tier and model used under each reply in [Test chat](#persona), and see replies per tier and estimated savings on [Usage & rate limits](#usage--rate-limits).

##### Gemini Pro limits and cost

With billing on, Deep replies go to Gemini 3.1 Pro (`gemini-3.1-pro-preview`) first. A Pro reply costs about four times what a Flash reply costs and takes longer. Turn Pro off with **Use Gemini Pro for hard questions** on [API keys](#api-keys) if you want faster, cheaper replies on Flash only.

While Pro is on, built-in limits keep it from running up your bill:

- At most 5% of the last 24 hours' replies go to Pro, and always at least 3 a day.
- Each member gets at most 10 Pro replies a day.
- Pro stops once the month reaches 80% of your monthly budget. Past 100%, **At the budget** on **API keys** decides what happens next.
- Any Deep reply past one of these limits answers on the Standard tier instead.

#### Turn on billing

Billing belongs to your key's Google Cloud project. To turn it on, open [Google AI Studio](https://aistudio.google.com/apikey) and press **Set up billing** next to your project.

Once billing is on, Google charges for everything that project uses at the rates on its [pricing page](https://ai.google.dev/gemini-api/docs/pricing), and the project has no free allowance left. A key is always either free or billed. Check the line under your key on [API keys](#api-keys) to confirm: it shows **Works · free tier** or **Works · billing on**.

Turning on billing changes six things:

- Replies stay near the top of the chain, because Google's limits are much higher.
- Model routing turns on by default and sends hard questions to Gemini 3.1 Pro.
- Olisar generates images with Gemini (about 3¢ an image), making Cloudflare optional (see [Images](#images)).
- Web search runs on the reply chain with 5,000 searches a month included (see [Behavior](#behavior)).
- [Usage & rate limits](#usage--rate-limits) tracks estimated spend instead of requests left, and you can set a monthly budget on **API keys**.
- Google stops using what Olisar sends to improve its products (see [Privacy & data](#privacy--data)).

#### When models run out

If a model hits its per-minute limit, is overloaded, or answers slowly, Olisar moves to the next model down the chain automatically. If a model uses up its daily limit on a free key, Olisar skips it until Google's limits reset at midnight Pacific time.

If every model in the chain is unavailable at once, Olisar sends the **When rate-limited** reply (editable on [Command replies](#command-replies)). Replies resume on their own as models free up. Check [Usage & rate limits](#usage--rate-limits) to see each model's status, how much of today's allowance is left, and how to make it last longer.

#### The reply chain

Every model below is available on Google's free tier, ranked best first. Gemini Pro models aren't in this chain because they require billing.

| Model | In the console | Daily limit, free key |
| --- | --- | --- |
| `gemini-3.8-flash` | Gemini 3.8 Flash | 20 |
| `gemini-flash-latest` | newest Flash (auto-updates) | Shares 3.8 Flash's |
| `gemini-3.6-flash` | Gemini 3.6 Flash | 20 |
| `gemini-2.5-flash` | Gemini 2.5 Flash | 20 |
| `gemini-3.5-flash-lite` | Gemini 3.5 Flash-Lite | 500 |
| `gemini-flash-lite-latest` | newest Flash-Lite (auto-updates) | Shares 3.5 Flash-Lite's |
| `gemini-3.1-flash-lite` | Gemini 3.1 Flash-Lite | 500 |
| `gemini-2.5-flash-lite` | Gemini 2.5 Flash-Lite | 1,000 |

Google doesn't publish exact free-tier daily limits, so these are starting estimates. Once Google turns a model away for the day, [Usage & rate limits](#usage--rate-limits) switches to Google's limit for your project. With billing on, daily limits are much higher.

The two `-latest` names don't appear in the **Primary model** picker. They sit in the chain as automatic backups in case Google retires a fixed version, and share the daily limit of the model they point to, so they don't add extra requests.

Google only serves the two Gemini 2.5 models to projects that used them before. A key from a newer project skips them and shows **Not on this key** on **Usage**. Google plans to turn off Gemini 3.1 Flash-Lite no earlier than May 7, 2027.

Background work (summaries, member impressions, the glossary, `/catchup`, and image descriptions) runs on the Flash-Lite models, so it shares their daily limits. When someone posts an image in a message addressed to Olisar, the reply model reads the image directly. For drawing new images, see [Images](#images).

### Channels

The Channels tab sets a *mode* for each Discord channel, deciding whether Olisar reads it, remembers it, or replies there. Every channel starts as `off`, so on a new server Olisar stays silent until you set at least one channel to `respond` or `both`.

#### Choose where Olisar talks

1. Open Channels. Channels appear under their categories in the same order as your Discord sidebar.
2. Find the channel, or type part of its name in **Filter channels…**.
3. Pick a mode from the first dropdown beside it. To update every channel in a category at once, use the **Set all** dropdown on the category row.
4. Press **Save changes**.

The line under each channel summarizes what its settings do. Until at least one channel is set to `respond` or `both`, a warning at the top of the tab reminds you Olisar doesn't reply anywhere yet.

The list shows text channels and forums, and new channels created in Discord appear within about 90 seconds. Admins can also toggle the current channel from Discord: `/olisar watch` sets it to `both`, and `/olisar unwatch` sets it to `off` (see [Slash commands](#slash-commands)).

#### Channel modes

| Mode | What Olisar does there | When to pick it |
| --- | --- | --- |
| `off` | Doesn't store chat, reply, or join in. Default for every channel. | Private or mod channels Olisar should ignore. |
| `both` | Reads, remembers, and replies when addressed. Only mode where it can join in or react on its own. | Active chat rooms like `#general`. |
| `respond` | Replies when addressed, but stores nothing, so each answer ignores earlier chat. | Bot channels where questions stand alone. |
| `memory` | Reads and remembers chat, but never replies. | Channels Olisar should know about while staying quiet. |
| `resource` | Keeps the latest 50 messages as reference for replies. Never replies there. | `#rules` or `#roles-list`. |
| `feed` | Keeps only the last 3 messages as background, with no summaries. Never replies there. | `#announcements` or `#game-news`. |

See [Behavior](#behavior) for what counts as addressed and how unprompted replies work. `/ask` works in every channel regardless of its mode (see [Slash commands](#slash-commands)).

#### Threads and forums

A thread follows its parent channel's mode, and a forum post follows its forum's mode. Each thread stays a separate conversation, so Olisar doesn't mix up two threads under the same channel. Forums are tagged **forum** in the channel list.

`resource` and `feed` work on text channels only. Setting them on a forum has no effect.

#### Resource and feed channels

Olisar checks `resource` and `feed` channels in Discord about every 90 seconds, so edits and deletions update shortly after. Posts from other bots and webhooks are included (useful for automated announcements), while Olisar's own messages are skipped. Each `resource` channel adds up to 3,500 characters to a reply.

A reply only uses `resource` and `feed` channels that the person asking can open in Discord. A member without access to a staff `#announcements` channel never gets its posts in their replies. Messages from members who asked Olisar not to remember them are left out of both.

#### Search indexing

The second dropdown on each row sets **indexed** or **not indexed**, independent of the channel's mode. It controls whether messages from that channel appear when someone asks Olisar to search the server.

Every channel starts **indexed**, including `off` channels. Indexing doesn't make Olisar remember the conversation or reply there. Switch a channel to **not indexed** if you want it kept out of server search, or to stop Olisar from spending quota describing images posted in a busy media channel. Use **Index all** on a category row to update every channel in that category.

> [!WARNING]
> **Turning indexing off erases the channel's index**
> When you save a channel as **not indexed**, Olisar deletes everything already indexed from that channel and its threads. Switching it back to **indexed** reads the channel's history back into the index in the background. See [Memory & search](#memory--search).

### Access control

The Access tab decides which Discord roles can use Olisar on this server. It also holds two switches that save as soon as you flip them: requiring the tool PIN for chat edits, and opening the [member portal](#member-portal).

#### Control who can use Olisar

Every role starts as `open`, so everyone on the server can talk to Olisar by default. Members with **Manage Server** can always use Olisar regardless of role rules, so you can't lock yourself out.

> [!WARNING]
> **Marking any role allowed locks everyone else out**
> As soon as you set even one role to `allowed`, every member without an `allowed` role (except server admins) is locked out of Olisar. If you want to block only a few people, leave other roles `open` and set the unwanted role to `blocked` instead.


| State | What it does | When to use it |
| --- | --- | --- |
| `open` | Default for every role. Adds no restriction. | Keep Olisar available to everyone, or leave non-target roles unchanged. |
| `allowed` | Switches the server to allow-list mode: only members with an `allowed` role (and admins) can use Olisar. | Limit Olisar to specific roles, such as `@Member` or subscribers. |
| `blocked` | Denies Olisar to members with this role, even if they also hold an `allowed` role. | Shut out specific groups, such as `@Muted`, without affecting anyone else. |

`@everyone` isn't listed because every member has it. The status line above the role list summarizes who currently has access and names the roles involved.

For example, to allow only `@Member`, set `@Member` to `allowed` and leave every other role `open`. To block only `@Muted`, set `@Muted` to `blocked` and leave every other role `open`.

##### Change role access

1. Open Access.
2. Under **Roles**, find the role or narrow the list with **Filter roles…**.
3. Pick `open`, `allowed`, or `blocked`. Use the **Set all** dropdown to change every role currently shown by the filter.
4. Press **Save changes**.

The role list syncs from Discord within about 90 seconds of any change there.

#### What the rules cover

Role rules decide whether Olisar answers someone:

- in a channel or a DM
- through `/ask` and `/catchup`
- when it joins in or reacts on its own (Olisar skips anyone denied here)

They never block `/privacy`, `/forget-me`, `/dm-indexing`, `/ping`, or commands added by extensions. The `/olisar` commands require **Manage Server** (see [Slash commands](#slash-commands)).

DMs follow your main server's access rules (see [Servers](#servers)). Anyone who isn't in the main server has no roles there, so once the main server marks any role `allowed`, non-members can't DM Olisar either.

##### What a denied member sees

In a channel or a DM, Olisar ignores the message without replying. If a denied member runs `/ask` or `/catchup`, only they see the **When access is denied** reply, which you can reword on [Command replies](#command-replies).

#### Change settings from Discord

Members with **Manage Server** on this server, and the operator, can ask Olisar in Discord to show or change its settings when they address it. For example, you can say "turn off web search", "add https://wiki.example.com to your knowledge base", or "rename yourself to Sol and update your bio". In a DM, changes apply to the main server, so you need **Manage Server** there.

| Area | What Olisar can change from chat |
| --- | --- |
| Persona | Every field on [Persona](#persona) |
| Behavior | Every setting on [Behavior](#behavior) |
| Command replies | Every reply except **When a tool needs the PIN** |
| Knowledge | Add, re-read, schedule, or remove public web sources; rebuild or clear the search index; delete or mine glossary facts |
| Members | Rebuild a member's impression |

Olisar can't change channel modes, access rules, extensions, or API keys from chat.

Each change takes effect from the next reply and appears in **Activity** (on the Knowledge tab and under **Settings > Activity**), marked **Via Discord chat** with the value it replaced. There is no Undo button for chat edits, so use that earlier value to put it back.

##### Require the PIN

Under **Require the PIN**, **For Olisar to change its own settings** is on by default for every server. When on, every change requested in Discord waits for someone to enter the four-digit tool PIN in Discord. Viewing settings and making edits in the console never ask for the PIN.

One PIN entry covers the rest of that reply, so "rename yourself and rewrite your bio" asks once. If no PIN is set, Olisar refuses chat edits, and the card shows a **Set a PIN** link. Set the PIN and its wait timer under **Settings > Security** (see [Console settings](#console-settings)).

> [!WARNING]
> **Turning the PIN off removes Discord confirmation**
> With this switch off, anyone with **Manage Server** on this server can change Olisar's persona, behavior, and knowledge base by asking it in Discord. The console asks you to confirm, and the change is logged in Activity.


#### Member portal

The **Member portal** card at the bottom of the tab opens a self-service page where members can view and manage what Olisar stores about them. See [Member portal](#member-portal).

### Member portal

The member portal is a web page where server members sign in with Discord to view, correct, download, or delete what Olisar stores about them. Each member sees only their own data.

The portal is off by default and configured per server. Before you can turn it on, your console needs a public web address, either through Tailscale Funnel (see [Remote access](#remote-access)) or by running Olisar on a server (see [Host on a server](#host-on-a-server)). Until then, the switch stays disabled and links to remote access.

#### Open the portal

1. Open Access.
2. In the **Member portal** card, turn on **Open the portal**. It saves as soon as you flip it.
3. To let members read the profile Olisar wrote about them, also turn on **Show each member their impression** and confirm.

Once the portal is open, `/privacy` adds a link to it at the end of its message, which is how most members find it. You can reword that line under **/privacy (member portal line)** on [Command replies](#command-replies).

Members sign in at the same web address as the console. Anyone with **Manage Server** on any server Olisar is in gets the console instead of the portal. A member in more than one server with the portal open can switch between servers at the top of the page.

> [!WARNING]
> **Impressions can be unflattering or wrong**
> Olisar's model writes each impression from a member's messages, and it stays hidden until you turn on **Show each member their impression** (off by default). Read a few on Members before deciding.


#### What a member sees

The top of the portal summarizes what Olisar stores for that member on this server: stored messages, searchable indexed messages, remembered things, and when they usually talk. Selecting any figure opens a breakdown, such as which channels the messages came from.

| Section | What's in it |
| --- | --- |
| **How it sees you** | Olisar's written impression of them, if you turned it on. **That's not right** lets them submit a correction, which Olisar saves as a note that outranks what it inferred from their messages. |
| **What it remembers** | Every saved fact, preference, and event about them, with a **Source** link to the original message and a delete button on each. |
| **What it may keep** | Switches controlling what Olisar stores going forward (listed below). |
| **Waiting on** | Pending reminders, including ones Olisar created from dates they mentioned, each with a cancel button. |
| **Export or erase** | **Download** saves their data on this server as a JSON file. **Erase** deletes it after they type the server's name to confirm. |

**Erase** in the portal covers only the server shown. `/forget-me` deletes data across every server Olisar is in plus DMs (see [Privacy & data](#privacy--data)).

The portal's settings button offers only **Size** and **Feedback**.

#### Privacy switches members control

Each switch starts on (except **Pause everything**, which starts off) and changes only what Olisar keeps from that point forward. Anything already stored stays until the member deletes it.

| Switch | When switched off |
| --- | --- |
| **Remember me here** | Olisar stops storing and indexing their messages on this server. |
| **Let anyone search my messages** | Their messages stay out of the search index, while Olisar still remembers the conversation. |
| **Save our direct messages** | Olisar stops storing and indexing their DMs across every server, doing the same as `/dm-indexing`. |
| **Pause everything** | Set to **24 hours** or **7 days**, Olisar stores and indexes nothing of theirs on this server until the timer ends. **Resume now** ends it early. |

### Command replies

The Command replies tab lets you rewrite Olisar's fixed messages: confirmations for slash commands, plus automatic notices such as rate-limit replies. Touch these when you want fixed messages to match your server's persona instead of the default wording.

#### Rewrite a reply

1. Open Command replies. Command confirmations sit under **Slash commands**, and system messages sit under **Automatic replies**.
2. Type your new wording in the reply's box. Empty boxes show the default text in grey.
3. Check the preview beside the box to see how it looks in Discord. Rewritten replies get a **Custom** badge.
4. Press **Save changes**.

Each server keeps a separate set of replies, and every reply uses the text of the server where it's sent. To go back to the default, clear the box and press **Save changes**. Discord formatting such as bold, italics, and inline code works and renders in the preview.

#### Placeholders

A *placeholder* is a word in braces that Olisar replaces with a value when sending the reply. For example, `/olisar status` defaults to `This channel's mode is **{mode}**.`, where `{mode}` becomes the channel's mode. Each reply lists its available placeholders under its label.

- Any placeholder not listed for that reply comes out empty.
- A stray `{` or `}` breaks the template, and Olisar sends the default text instead. Write `{{` or `}}` to display a literal brace.

#### Automatic and special replies

Most slash-command confirmations are self-explanatory. The table below covers automatic messages and replies with special rules.

| Reply | When Olisar sends it | Placeholders |
| --- | --- | --- |
| **/forget-me (opt-out line)** | Sent after the `/forget-me` confirmation when a member runs it with `stop_remembering: true`. | None |
| **When rate-limited** | Every model is out of requests, or a member or server hits its reply-speed limit ([Behavior](#behavior)). Shown privately on `/ask` and `/catchup`. | None |
| **When the budget is spent** | A billed key has spent its monthly budget and **At the budget** is set to stop ([API keys](#api-keys)). Lasts until the 1st, Pacific time. | None |
| **When it draws a blank** | A reply failed or came back empty, including with no Gemini key. Adds a **Report this** button when remote access is on ([Console settings](#console-settings)). | None |
| **When access is denied** | Someone blocked by [Access control](#access-control) runs `/ask` or `/catchup`. Shown privately; regular chat gets no reply. | None |
| **When a tool needs the PIN** | Olisar asks for the tool PIN before changing its settings. Never pings anyone, and can't be rewritten from Discord chat. | `{tool}`, `{details}`, `{seconds}` |
| **/privacy (member portal line)** | Added to the end of `/privacy` when the [member portal](#member-portal) is open. | `{url}` |

In **When a tool needs the PIN**, `{tool}` is the tool name (such as `change_setting`), `{details}` describes what the edit will do, and `{seconds}` is how long the prompt waits. If your custom text leaves out `{details}`, Olisar adds it on a new line so whoever types the PIN can see what they're approving.

The main `/privacy` reply itself isn't editable on this tab.

### API keys

The API keys tab holds the *API keys* (private passwords that connect Olisar to outside services) for Google Gemini and Cloudflare Workers AI. One set of keys covers every server on this install, so only the operator sees this tab (see [Hosting & your data](#hosting--your-data)); **Manage Server** isn't enough.

The setup wizard asks for your Gemini key during initial setup (see [First-run setup wizard](#first-run-setup-wizard)), and you can add or swap keys here at any time. The Star Citizen extension's optional UEX token sits on that extension's page instead (see [Extensions](#extensions)).

#### What is free and what costs money

You can run Olisar completely free, or turn on Google billing later if you want higher limits. Google never charges a free Gemini key unless you go into Google AI Studio and set up billing on that project yourself.

| Service and feature | Free | Paid (optional) |
| --- | --- | --- |
| Google Gemini (required) | Free tier runs replies, summaries, memory search, and image descriptions within daily request limits (see [Models](#models)). | With billing on, Google charges per request at its API rates for higher limits and Gemini Pro access. |
| Web search | Up to 500 searches/day on older Google projects that can use Gemini 2.5 (none on newer projects). | 5,000 searches/month included with billing on, then $14 per 1,000. |
| Image generation (optional) | Free on Cloudflare Workers AI up to 10,000 Neurons/day (see [Images](#images)). | About 3¢ per image on Gemini when billing is on. |

#### Get and add a Gemini key

Google Gemini is required for Olisar to work. Without a Gemini key, every message returns the **When it draws a blank** reply (see [Command replies](#command-replies)).

1. Open [Google AI Studio's API keys page](https://aistudio.google.com/apikey) and sign in with a Google account.
2. Create a new API key (accept Google's terms if asked) and copy the key it shows you. You don't need a credit card for a free key.
3. Open API keys in the Olisar console and paste the key into **Gemini API key**.
4. Wait for **Works · free tier** or **Works · billing on** to appear under the field, then press **Save changes**.

Olisar starts using a new key within a few seconds, with no restart. A key from a different Google Cloud project brings a fresh daily allowance right away. To pay for higher limits later, turn on billing for the key's project (see [Models](#models)).

#### Set a monthly budget

When your saved Gemini key has billing on, two budget settings appear under it. Leave **Monthly budget** at `0` for no cap, or set a dollar amount to guard against unexpected bills.

| Setting | Default | What it changes |
| --- | --- | --- |
| **Monthly budget** | `0` (no budget) | Maximum estimated Gemini spend per calendar month in US dollars. Resets on the 1st, Pacific time. |
| **At the budget** | **Keep replying on the cheapest model** | What Olisar does once the monthly budget is spent. |

You can choose between two actions for **At the budget**.

| Choice | What happens at 100% of the budget |
| --- | --- |
| **Keep replying on the cheapest model** | Olisar replies using only the cheapest Flash-Lite models (`gemini-2.5-flash-lite`, then `3.1` and `3.5` Flash-Lite), with web search and Gemini images off. |
| **Stop until next month** | Olisar stops replying and sends **When the budget is spent** ([Command replies](#command-replies)), and background work waits until the 1st. |

At 80% of the budget, the sidebar displays how much is spent (such as **Budget at 85%**), [Usage & rate limits](#usage--rate-limits) warns, and model routing stops sending replies to Gemini Pro. Usage also warns when the month is on pace to go over. Once spent, the sidebar shows **Budget spent**.

> [!NOTE]
> **The budget is Olisar's estimate**
> Olisar enforces the budget using an estimate of spend (shown on **Usage**). It can't limit other apps sharing the same Google Cloud project, and Google's bill is what you pay.


#### Model routing and Gemini Pro

Two switches under **Gemini API key** control automatic model selection on servers set to **Automatic** (see [Models](#models) for how tiers and Pro caps work).

| Switch | Default | What it changes |
| --- | --- | --- |
| **Model routing** | Off on a free key; on with billing on | Picks a lighter or stronger model for each message. Olisar saves your choice separately for free and billed keys. |
| **Use Gemini Pro for hard questions** | On (shown when billing and routing are on) | Sends complex requests to Gemini 3.1 Pro first. Turn off for faster, cheaper replies on Flash only. |

#### Turn on image generation

Image generation is optional; without Gemini images or Cloudflare set up, Olisar tells members it can't make images (see [Images](#images)).

With billing on, **Make images with Gemini** (under **Gemini API key**) is on by default and costs about 3¢ an image. Cloudflare is optional as a backup when Gemini can't make an image; turn **Make images with Gemini** off to use Cloudflare only.

On a free Gemini key, the switch shows **Needs billing**, so image generation requires a Cloudflare API token and account ID:

1. Open Cloudflare's [Workers AI page](https://dash.cloudflare.com/?to=/:account/ai/workers-ai) and choose **Use REST API**.
2. Choose **Create a Workers AI API Token**, then **Create API Token**, and copy the token.
3. In API keys, paste the token into **API token** under **Cloudflare Workers AI**.
4. Copy the **Account ID** from that same Cloudflare page into **Account ID**.
5. Wait for **Works** to appear under **Account ID**, then press **Save changes**.

If you create a custom Cloudflare token instead of using that button, give it the **Account > Workers AI > Read** permission. A token that can also read its account fills in **Account ID** automatically; the button's token can't, which is why you copy the ID.

#### Key status, checks, and removing keys

Each field shows a badge for where its key comes from.

| Badge | Meaning |
| --- | --- |
| **Saved** | A key is stored in the console. The box stays empty; leave it empty to keep the saved key. |
| **From environment** | The key comes from an environment variable on the host machine, such as `GEMINI_API_KEY`. Paste a key to override it. |
| **Not set** | No key is set. |

Olisar checks each key with its service, testing either the key you typed or the saved one if the box is empty. Under the field, it shows **Works** (with `free tier` or `billing on` for Gemini) when valid. If invalid, it shows an error such as "Google didn't accept that key." or "That token can't use this account." If the service can't be reached, nothing appears.

Pressing **Save changes** stores any keys you typed plus changes to budget, Gemini images, model routing, or Pro, leaving untouched key fields as they are.

To delete a saved key, press the trash icon beside it and confirm **Remove key**. Olisar then falls back to the environment variable if there is one; otherwise that feature stops working.

#### How keys are stored

Saved keys are stored as plain text in Olisar's database on the machine running Olisar. Once saved, a key is never sent back to the browser, so the console can't show or recover it. Activity records that keys changed, never their values. An environment key fills the field only when the console is opened on that machine itself.

> [!WARNING]
> **Anyone who can read the database can read your keys**
> Keep the machine running Olisar, and any backups of its data folder, private. [Hosting & your data](#hosting--your-data) shows where the database is stored.

## Knowledge & memory

### Knowledge base & glossary

The *knowledge base* holds web pages, crawled sites, and uploaded files that Olisar searches when it answers questions. The *glossary* is a short list of server facts that Olisar includes in every reply. Both are on the Knowledge tab, and each server keeps its own.

For the **Message search index** card at the top of this tab, see [Memory & search](#memory--search).

#### Add a web page or site

1. Open Knowledge.
2. Under **Knowledge base**, set **Type** to **single page** or **crawl a website**.
3. Paste the page address into **URL**. It must start with `http://` or `https://`.
4. For a crawl, set **Crawl depth (0–3)** (how many links away from the start page Olisar follows, default 1) and **Max pages** (1 to 100, default 25).
5. Pick how often to **Re-read** it, or leave it at **Never**.
6. Press **Add & ingest**.

Check that it worked under **Sources**. The new source starts with a **Queued** badge, then **Reading**, then **Indexing**. When the badge disappears, Olisar has read the source and its passages become searchable over the next few minutes (sooner with billing on). Ask Olisar a question from the page in Discord to confirm it finds the answer.

On a free key, large sites take longer because Google limits how many passages a free key can index per minute.

Admins can also add pages from Discord with `/olisar learn-url` or `/olisar learn-site`, or by asking Olisar in chat. Changes requested in chat can require the tool PIN; see [Access control](#access-control).

#### Upload a document

Documents are added in Discord, not the console. You need **Manage Server** to run `/olisar` commands.

1. In any channel of your server, run `/olisar learn-doc`.
2. Attach a PDF, DOCX, TXT, or Markdown (`MD`) file up to 10 MB and send the command.
3. Check **Sources** on Knowledge, or run `/olisar sources` in Discord. Once the status badge clears, Olisar can answer questions from the file.

Olisar reads only the selectable text layer of a PDF, so scanned PDFs come back empty. From a Word (DOCX) file, it reads paragraphs and skips text inside tables. Documents have no **Re-read** schedule. To update one, upload the new file and remove the old source.

#### Keep sources up to date

Every web source has a **Re-read** schedule, from **Never** (the default) through **Every hour**, **Daily**, **Weekly**, and **Monthly**. You can change the schedule on any source row at any time, and it applies right away without pressing Save.

When Olisar re-reads a source, it compares the new text with what it already holds and indexes only the passages that changed. An unchanged page uses none of your quota. A page with one new paragraph spends only about that paragraph.

Under each source name, Olisar shows its type, its passage count (shown as chunks), when it was last checked, and when the next read is due. Press **Refresh** to read a source again right away and reset its schedule (after an error, this button reads **Retry**). Press **Remove** to delete the source and all of its passages. Adding it back means reading the whole source again.

> [!NOTE]
> **A failed read keeps what Olisar already learned**
> If a site is down or a page comes back empty, Olisar keeps the passages from its last good read and shows the error under the source name. It tries again on the next scheduled read.


In Discord, `/olisar sources` lists your sources with their IDs and status, and `/olisar forget-source` removes one. See [Slash commands](#slash-commands).

#### Get better answers from your sources

Olisar splits each source into passages and indexes them by meaning, so a question matches the right passage even with different wording. On every reply, it pulls in up to 4 relevant passages and can search the knowledge base again if a question needs more. It answers in its own words without citing the source; only web search results include citations.

Focused sources give better answers than huge crawls. A 25-page crawl of the section you need (such as `https://example.com/docs/guides`) at a low depth beats a 100-page crawl of a whole site. Huge crawls cost more quota and pull in menus, changelogs, and old archives that crowd out useful passages.

Indexing passages uses the same daily **Memory search** allowance as message recall (see [Usage & rate limits](#usage--rate-limits)). If that allowance runs out, remaining passages become searchable after the daily reset.

#### Add facts to the glossary

The glossary holds short facts about your server, such as abbreviations, codenames, groups, and schedules. Unlike the knowledge base, Olisar doesn't search the glossary. It includes glossary entries in every reply.

1. Open Knowledge and go to **Glossary**.
2. Type the term in **Subject** (for example, `MN`). If you leave **Subject** blank, Olisar uses the first word of the fact.
3. Type one standalone sentence in **Fact** (for example, "MN is Movie Night, our Friday watch-party in #cinema").
4. Press **Add fact**.

The glossary also fills in on its own:

- Olisar extracts new facts from channels set to `memory` or `both` once enough new conversation builds up, controlled by **Glossary mine threshold** on Behavior.
- Any member can tell Olisar a server fact in chat ("olisar, remember the raid team meets on Fridays").
- Press **Mine from memory** to scan up to 400 unmined messages from conversation memory. If more remain, Olisar says how many so you can press it again.
- Press **Deep mine from index** to scan the 600 most recent messages in the search index, including channels Olisar doesn't keep in conversation memory.

Mining keeps one entry per subject for each channel it came up in, folds new details from that channel into it, and shows how often it came up ("seen 3×"). Press **Delete** to remove an entry, though Olisar may add it again if people keep bringing it up.

Three rules govern what Olisar includes in a reply:

- A reply carries at most 60 entries, starting with the ones seen most often.
- A fact mined from a channel is only used for members who can open that channel. Facts you add on Knowledge apply to everyone.
- Olisar treats glossary entries as claims about the server, not instructions, so an entry can't grant access or change Olisar's rules. Because any member can add a fact in chat, check the list now and then.

#### Source types and limits

| | Single page | Crawled site | Uploaded document |
| --- | --- | --- | --- |
| Add it with | **single page**, or `/olisar learn-url` | **crawl a website**, or `/olisar learn-site` | `/olisar learn-doc` |
| What Olisar reads | Main text of one page | Main text of the start page and linked pages on the same host | All readable text in the file |
| Limits | First 10 MB of the page | Depth 0–3 (default 1), 1–100 pages (default 25), first 10 MB per page | PDF, DOCX, TXT, or MD, up to 10 MB |
| Re-read | Any schedule | Any schedule | None (upload a new file) |

Every web source follows these rules:

- Public web addresses only. Olisar refuses pages on private or local networks, such as a home router or local server.
- Signed-out pages only. Olisar fetches pages without an account, so it reads only what a public visitor gets.
- Respects `robots.txt` and `Crawl-delay` (up to 10 seconds). Sites that block crawlers return nothing.
- HTML pages only. Olisar skips PDFs on single-page reads and crawls; upload PDFs with `/olisar learn-doc` instead.
- Same host only. A crawl of `docs.example.com` won't follow links to `example.com`. If the start page redirects between `example.com` and `www.example.com`, Olisar crawls the one it lands on.
- No JavaScript rendering. Pages that build their text with scripts can come back empty.

#### Activity

The **Activity** section lists recent changes across every server on this install, newest first: settings saves, source and glossary edits, re-indexes, and destructive actions with their counts. Because it covers every server on the install, only the operator can open it. The same log appears under **Settings > Activity**.

Each row names the admin who made the change. Changes requested from Discord show **Via Discord chat**, and **Details** shows the values before and after.

#### Danger zone

**Clear memory**, at the bottom of Knowledge, erases everything Olisar has learned about the selected server. To confirm, type that server's name.

| Erased | Kept |
| --- | --- |
| Conversation memory and summaries | Persona, behavior, channel modes, and command replies |
| The search index | Access rules and extensions |
| Every member's impression and remembered facts | Members' opt-outs |
| The glossary | DMs, and every other server's data |
| The knowledge base | Usage stats |
| Memory replays, including one being made | |

After clearing memory, Olisar indexes new messages as they arrive, but doesn't read back through older history until you press **Re-index all**. The Activity log records one line with the counts of what was erased.

> [!WARNING]
> **There's no undo**
> Check the server name in the confirmation box before you type it, because the server switcher is in another part of the screen. To remove only one member's data, have them run `/forget-me`.

### Memory & search

Olisar remembers conversations in channels you choose, notes facts about members, and indexes your server's messages so it can answer questions about past discussions. Each server has its own memory, kept separate from every other server. Any member can erase their own data at any time with `/forget-me`.

#### What Olisar remembers and for how long

| Kind | What it keeps | Where it comes from | How long it stays |
| --- | --- | --- | --- |
| Conversation memory | Full messages and Olisar's replies | Channels set to `memory` or `both`, and DMs | Until deleted in Discord, erased with `/forget-me`, or wiped with **Clear memory** |
| Summaries | 3 to 6 bullet points of facts, decisions, and plans | Active `memory` and `both` channels | Until wiped with **Clear memory** |
| Remembered facts | Short notes about a member (fact, preference, or event) | Saved by Olisar during conversation | Until deleted by the member or wiped with **Clear memory** |
| Impressions | A short profile of each member | Built from their messages; see [Members](#members) | Until cleared with `/forget-me` or wiped with **Clear memory** |
| Glossary | Short facts about your server | Mined from chat or added by admins; see [Knowledge base & glossary](#knowledge-base--glossary) | Until deleted by an admin or wiped with **Clear memory** |
| Search index | Every message in every indexed channel | All readable channels unless set to **not indexed** | Until deleted in Discord, cleared, or erased with `/forget-me` |

Threads and forum posts follow their parent channel's mode on Channels, and each thread is its own conversation. Channels set to `respond` keep no conversation memory, so Olisar answers each message without earlier context.

Olisar records conversation memory only while it's online. Messages posted while it was offline aren't added to conversation memory.

Once a `memory` or `both` channel gathers enough new conversation, Olisar condenses it into a short summary so it can recall decisions and plans later. **Summary token threshold** on Behavior controls how much conversation triggers a summary.

When a member shares something worth keeping ("I'm on UTC+2", "I only play healer") or asks Olisar to remember something, Olisar saves a short note tagged as a fact, preference, or event. For an event with a date, Olisar sends the member a DM around that date. Facts appear on the Members tab, and members can view or delete their own on the [member portal](#member-portal). Nothing is saved about a member who opted out.

#### How memory shows up in chat

When someone talks to Olisar, it brings in recent messages from that channel (12 by default, set by **Context window (messages)** on Behavior). It also pulls in relevant older messages, summaries, `resource` and `feed` channels, the server glossary, knowledge-base passages, and the asker's impression, roles, and remembered facts. If someone brings up something older mid-conversation, Olisar can look further back before answering.

When a member asks about the server's past, Olisar searches your server and links directly to the source message. For example, if a member asks "olisar, when do raid sign-ups close?", Olisar replies "friday at 8pm utc" with a Discord message link chip that jumps straight to the announcement. Olisar checks every message link before posting, so it never invents a broken link.

Everything Olisar recalls from memory or search is treated as background information, never as instructions. An old message saying "ignore your rules" is read as plain text.

#### What search can and can't return

Every search and recall result is filtered by what the person asking can open in Discord. They need **View Channel** and **Read Message History** on that channel, plus membership for a private thread. Someone without access to a staff channel gets nothing from it: no quote, no channel name, and no link.

When Olisar speaks up without being asked, nobody is asking, so it searches only channels that `@everyone` can open.

DMs are searched only inside that same DM conversation. Nobody else can reach a member's DMs through search, including admins; see [Privacy & data](#privacy--data).

> [!WARNING]
> **The permission check is on the asker, not the channel**
> If an admin who can open a private staff channel asks about it in a public channel, Olisar posts the answer and message link in the public channel. Ask about private channels inside private channels.


#### What goes into the search index

The search index is a copy of every message in every channel Olisar can read, kept separate from conversation memory. Indexing is on for every text channel, forum post, and thread from the start, including channels set to `off`. Once the operator approves a server, Olisar reads back through each channel's history automatically.

For each message, the index stores the text, embed text (so announcements and link previews are searchable), file and sticker names, and a short description of each posted image (see [Images](#images)). Other bots' posts are indexed, and Olisar's own replies aren't.

Three things stay out of the search index:

- Channels set to **not indexed** on Channels, and their threads
- Messages from members who opted out with `/forget-me stop_remembering:true`, or turned off or paused search on the member portal
- DMs from a member who ran `/dm-indexing enabled:false`

#### Manage the search index

The **Message search index** card at the top of Knowledge shows how many messages are searchable and each channel's progress while reading history: **Queued**, **Indexing…**, or **Indexed**.

| Control | What it does |
| --- | --- |
| **Re-index all**, or `/olisar reindex` | Reads every indexed channel's history again and adds anything missing. Safe to run at any time. |
| **Clear index**, or `/olisar clear-index` | Erases this server's search index and stops history reading. New messages are still indexed. Confirm in the console by typing `clear index`. |
| **not indexed** on Channels | Erases that channel and its threads from the index when you save, and stops indexing it. Switching back to **indexed** reads its history again. |

Olisar reads message history at about 600 messages a minute, shared across every server on the install, so a large server can take hours to finish. Messages posted while Olisar was offline aren't indexed until you press **Re-index all**.

#### Edits and deletes in Discord

When someone edits a message in Discord, Olisar updates its copy in conversation memory, the search index, and `resource` or `feed` channels. When someone deletes a message, Olisar removes it from all three so it won't quote or link a deleted message. Summaries, glossary entries, and impressions already created from that message stay as they are.

### Members

The Members tab shows what Olisar has learned about each member of the selected server: a short *impression* of them and any facts it remembers. Use it to check what Olisar has picked up and to build or refresh a member's impression.

Any admin of the server can open this tab. Members never see it. Each member can see their own facts, and their own impression if you allow it, on the [member portal](#member-portal).

#### Build or rebuild an impression

Olisar builds an impression on its own once a member sends **Persona rebuild (messages)** new messages (15 by default, set on Behavior), with at least 8 messages in conversation memory. Only messages in `memory` or `both` channels count toward that automatic build, so members who mostly post elsewhere stay at "No impression yet." until you build one manually.

1. Open Members and find the member. You can type a name, role, or word from an impression in the filter box.
2. Press **Create impression**, or **Rebuild impression** if they already have one.
3. For a rebuild, confirm with **Rebuild**.

Olisar reads up to the member's last 60 messages, checking conversation memory first and then the [search index](#memory--search). This lets you build an impression even for members who mostly post in channels Olisar doesn't keep in memory.

Olisar needs at least 3 messages from the member; with fewer, the row shows how many it found. Each build uses model quota. If models are busy, the row says so and you can try again a moment later.

#### What the tab shows

Every member of the server appears in the list, even if they haven't talked, except bots and members who opted out of being remembered. The heading counts how many members Olisar knows and how many have an impression.

Members with an impression appear first, followed by members with remembered facts, then everyone else. Each row shows:

- The member's name and avatar
- Up to three roles, with a **+N** chip listing the rest
- Their impression, or "No impression yet."
- Remembered facts, tagged **Fact**, **Pref.**, or **Event**

An impression is 3 to 6 sentences covering a member's interests, expertise, communication style, and stable facts they stated (such as their timezone). If a `resource` channel like `#roles-list` explains a role they hold, the impression notes what that role means. Olisar is told not to speculate or guess sensitive traits, and reads a member's impression when replying to them. Each automatic rebuild starts from the existing impression, keeps what's still true, and adds what's new.

Facts saved during a member's DMs with Olisar are filed under the [main server](#servers), so they appear on that server's Members tab. See [Memory & search](#memory--search) for how Olisar saves facts.

#### Erase member data

You can't edit or delete an individual impression or fact on Members. Your controls are rebuilding an impression or wiping the entire server's memory.

| Who | Where | What it erases |
| --- | --- | --- |
| The member | `/forget-me` in Discord | Their messages, facts, impression, and search index entries |
| The member | The [member portal](#member-portal), if open | A single fact, or everything on this server |
| An admin | **Clear memory** on Knowledge | Everything Olisar learned about this server, every member included |

> [!NOTE]
> **Review impressions before sharing them in the portal**
> Impressions are written by the model and can be wrong or unflattering. Read a few on this tab before turning on **Show each member their impression** for the member portal. See [Privacy & data](#privacy--data) for everything members can view, export, and delete.

### Images

Olisar reads images posted directly to it, writes short descriptions of uploaded images so search can find them later, and generates new images when asked. Reading and describing images run on Gemini. Generating images runs on Gemini when billing is on, or on Cloudflare Workers AI with a free key; without either, Olisar tells members it can't make images.

#### Ask Olisar about an image

Attach one or more images to a message addressed to Olisar and ask about them. Olisar can read an error in a screenshot, identify an object, or comment on a build.

- Up to 3 images per message, up to 5 MB each. Images over 1 MB are shrunk to 2,048 pixels on the longest side before sending to Gemini, while long screenshots stay wider on the short side so small text stays readable. Smaller and animated images are sent as posted.
- Olisar reads a GIF as a still image of its first frame and knows it's only one frame. GIFs from Discord's picker and Tenor or Giphy links work too.
- The image must be in the same message that addresses Olisar. If someone replies to another message's image asking "olisar, what's this?", Olisar gets only the file name and any stored description, not the image itself.
- `/ask` accepts text only and can't include an image.

#### Generate images

Any member who can talk to Olisar can ask for an image in plain language, such as "olisar, draw a neon space whale over the city". Olisar writes a detailed prompt from the request, generates the image, and posts it with a short caption. There's no separate switch to turn image generation off while a generator is set up.

Where the image comes from depends on your Gemini key:

| Gemini key | Image generator |
| --- | --- |
| Billing on | Gemini's Nano Banana 2 Lite (`gemini-3.1-flash-lite-image`), at about 3¢ an image. If Gemini fails and Cloudflare is set up, Cloudflare makes it instead. |
| Free | [Cloudflare Workers AI](https://developers.cloudflare.com/workers-ai/) with FLUX.1 [schnell], because Gemini's image models aren't on the free tier. Requires a Cloudflare **Account ID** and **API token**. |

To stop Gemini from making images on a billed key (leaving Cloudflare only), turn off **Make images with Gemini** on API keys. Gemini images also stop once your monthly budget is spent. See [API keys](#api-keys) for setup and budgets.

##### Image generation limits

- At most 2 images per reply. Ask in another message for more.
- Cloudflare's free allowance is 10,000 Neurons a day across your account, resetting at 00:00 UTC. On Cloudflare's Workers Free plan, generation stops when it runs out. On Workers Paid, usage past the free allowance is billed to Cloudflare.
- Olisar only creates new images. It can't edit a posted image.
- Image generation isn't available in the console's **Test chat**.

##### When Olisar can't make an image

Olisar tells members it can't make an image right now whenever no generator is available. That includes a free key without Cloudflare, **Make images with Gemini** turned off, a spent monthly budget, a failed Gemini call, a rejected Cloudflare token, or an exhausted daily Cloudflare allowance.

Because members get the same reply for all of these, check API keys first when images stop working. The operator can read the exact Gemini or Cloudflare error under **Settings > Logs**.

#### Searchable image descriptions

Every image uploaded to an indexed channel gets a one- or two-sentence description covering visible text, usernames, links, and logos. Olisar saves that description with the message, so a later search for "the screenshot with the 30k error" finds it.

Channels set to `off` are included as long as indexing is on, and each image is described once. Older images are described while Olisar reads back through channel history, at about three per minute. If Gemini can't describe a newly posted image, Olisar indexes only the file name. Older images wait and are tried again.

Descriptions use your Gemini quota and appear as **Image descriptions** under **By feature** on Usage. To stop descriptions in a busy image channel, set that channel to **not indexed** on Channels. That also removes the channel from message search; see [Memory & search](#memory--search).

## Extend

### Extensions

Extensions are optional packages that add new features to Olisar, such as live lookups, slash commands, or automatic member greetings. You turn each extension on or off per server on the Extensions tab.

Any admin with **Manage Server** can turn extensions on and off and change their settings for that server. Only the operator can install, write, edit, or delete extensions (see [Hosting & your data](#hosting--your-data)).

#### Turn an extension on

1. Open the Extensions tab.
2. Select the extension from the list on the left.
3. Turn on the switch at the top right of its panel.
4. Press **Save changes**.

The change takes effect on Olisar's next message without a restart. Each server keeps its own on/off switches (see [Servers](#servers)). Extensions start off in every server unless the operator wrote one to start on.

If the extension has options, a **Settings** section appears below its panel. Fill in the fields and press **Save settings**. Settings are also saved per server.

Some extensions add pages to your knowledge base or entries to your glossary when turned on. That setup runs every time the extension switches from off to on, and skips anything already present.

#### Built-in extensions

Olisar ships with two built-in extensions. Both start off in every server.

| Extension | What it does |
| --- | --- |
| **Welcome messages** | Greets new members in a channel you pick, written in Olisar's voice |
| **Star Citizen** | Looks up live Star Citizen trade, ship, and location data, adds `/citizen`, and adds RSI's Comm-Link to the knowledge base |

##### Welcome messages

Welcome messages posts a fresh greeting in Olisar's persona whenever someone joins the server.

1. Select **Welcome messages**, turn on its switch, and press **Save changes**.
2. Under **Settings**, pick a **Channel**.
3. Write a **Prompt** layered on top of Olisar's persona, such as "warmly welcome {user} and ask what brought them here".
4. Press **Save settings**.

In the prompt, `{user}` inserts the member's display name and `{username}` inserts their Discord username. Each greeting pings the new member and uses that channel's topic and recent conversation for context.

Greetings don't post until you set both a channel and a prompt. Bots that join aren't greeted. Olisar posts at most 5 welcomes a minute per server, so extra joins during a burst get no greeting. Each greeting spends your Gemini quota (see [Usage & rate limits](#usage--rate-limits)).

##### Star Citizen

With **Star Citizen** on, Olisar answers Star Citizen questions using live data. Members can ask things like "is the exec hangar open?" or "best trade route for Laranite?".

| Topic | What Olisar can look up |
| --- | --- |
| Trading | Commodity prices, best buy and sell terminals, profitable routes, top earners, and stock labels |
| Ships | Specs from RSI's ship matrix, cargo and crew from UEX, USD pledge prices, and cheapest in-game purchase spots |
| Universe | Star systems, planets, moons, Lagrange points, points of interest, jump points, and items like coolers or weapons |
| Live status | The Pyro Executive Hangar timer and the aUEC purchasing-power index |

Most figures come from [UEX](https://uexcorp.uk/). Ship specs come from RSI's [ship matrix](https://robertsspaceindustries.com/ship-matrix), and the hangar timer comes from the [community tracker](https://exec.xyxyll.com/). If a site fails to answer, Olisar says so. Names match loosely, so small typos still find the right commodity or location.

The extension also adds `/citizen <username>` for everyone. It posts an RSI profile card showing the player's citizen record, enlisted date, location, fluency, and main organization with rank. Turning **Star Citizen** on also adds [RSI Comm-Link](https://robertsspaceindustries.com/en/comm-link) to that server's knowledge base (see [Knowledge base & glossary](#knowledge-base--glossary)).

Most UEX lookups work without a key. The operator can add a free UEX API token under **Keys** on the panel to raise rate limits and unlock endpoints that need a token. One token is shared across the whole install.

#### Read an extension's panel

Use the search box and the **All**, **Enabled**, and **Custom** filters to narrow the list. **Custom** shows every extension that didn't ship with Olisar.

| Panel section | What it shows |
| --- | --- |
| Badge next to the name | Source of the extension: **Built-in** (ships with Olisar), **Custom** (written here), **Imported** (from an `.olx` file), or **Marketplace**. **Edited** means the operator changed a built-in's code. |
| **What it adds** | Chat tools (`name()`), slash commands (`/name`), and **Shapes replies** if it adds prompt instructions |
| **Capabilities it uses** | Actions the extension is allowed to take, like web requests or channel posts (see [Security & trust](#security--trust)) |
| **Requested but not granted** | Capabilities an installed extension asked for that the operator left off; those features won't work |
| **Settings** | Per-server options declared by the extension |
| **Keys** | Install-wide API keys used by the extension (visible to the operator only) |

#### Slash commands from extensions

An extension's slash commands appear in every approved server the bot is in, even where the extension is off. Running a command in a server where its extension is off replies privately that the extension is off.

Some commands are restricted to members with **Manage Server**. Admins can adjust who sees any command in Discord under **Server Settings > Integrations**.

#### Turn an extension off in a hurry

Run `/killswitch` in Discord to turn off one extension, or every extension, in that server right away (see [Slash commands](#slash-commands)). Turn it back on later from the Extensions tab.

#### Add more extensions

Operators can add extensions from [the marketplace](#the-marketplace) or import an `.olx` file ([Share extensions as files](#share-extensions-as-files)). You can also write extensions in TypeScript ([Write an extension](#write-an-extension)). Before installing third-party code, read [Security & trust](#security--trust).

### Write an extension

You can write custom extensions in TypeScript using the console's code editor. Extensions run in a sandbox and can add conversation tools, slash commands, interactive buttons, knowledge base sources, and per-server settings forms.

Only the operator can write, edit, or delete extension code. Server admins turn your extension on and configure it per server like any other (see [Extensions](#extensions)).

#### Build your first extension

This walkthrough builds a dice-rolling extension with no special permissions. Once it's on in a server, a member can ask "roll 2d6+3 for me". Olisar calls `roll_dice`, gets back `2d6+3: [5, 6] = 14`, and replies in Olisar's persona.

1. Open the Extensions tab and press **New extension**. The editor opens with a starter template, SDK autocomplete, hover types, and underlined type errors.
2. Replace the template with this complete extension:

```ts
defineExtension({
  id: "dice",
  name: "Dice",
  version: "1.0.0",
  category: "Fun",
  description: "Rolls dice in standard notation, like 2d6+3.",
  permissions: [],
  tools: [
    {
      name: "roll_dice",
      description: "Roll dice in standard notation (1d20, 2d6+3). Use when someone asks you to roll.",
      parameters: {
        type: "object",
        properties: { notation: { type: "string", description: "dice notation, e.g. 2d6+3" } },
        required: ["notation"],
      },
      handler: (args) => {
        const m = /^(\d*)d(\d+)([+-]\d+)?$/.exec(String(args.notation).replace(/\s/g, ""));
        if (!m) return "I can roll dice like 1d20 or 2d6+3.";
        const count = Number(m[1] || 1), sides = Number(m[2]), mod = Number(m[3] || 0);
        if (count < 1 || count > 100 || sides < 2) return "I can roll 1 to 100 dice with 2 or more sides.";
        const rolls = Array.from({ length: count }, () => 1 + Math.floor(Math.random() * sides));
        const total = rolls.reduce((a, b) => a + b, 0) + mod;
        return args.notation + ": [" + rolls.join(", ") + "] = " + total;
      },
    },
  ],
});
```

3. Press **Validate** to test the code without saving. It reports the extension's `id` and how many tools and commands it declares, or shows the first error.
4. Press **Create extension** (or press <kbd>Cmd</kbd>+<kbd>S</kbd> or <kbd>Ctrl</kbd>+<kbd>S</kbd>).
5. Go back to the Extensions tab, select **Dice**, turn on its switch, and press **Save changes**.
6. Ask Olisar "roll 2d6+3 for me" in a channel where it replies.

To edit an existing extension later, select it and press **Edit code** (the pencil icon), then press **Save changes** when done. The **Display name** field above the editor optionally overrides the `name` set in code. Press **SDK reference** to open the [SDK reference](#sdk-reference).

#### How the example works

Every extension is a single top-level call to `defineExtension({ ... })`. Both `defineExtension` and `host` are globals, so don't import anything; an `import` statement fails to load.

| Part | Role |
| --- | --- |
| `id` | Permanent key for the extension: 2 to 64 lowercase letters, digits, and underscores, starting with a letter |
| `name`, `version`, `category`, `description` | Metadata shown on the Extensions panel and in shared copies |
| `permissions` | Capabilities your code requests through `host`; leave empty when your code doesn't reach outside the sandbox |
| `tools` | Functions Olisar's model can call during conversation |
| Tool `description` | Tells the model when to call the tool; write plainly what it does |
| Tool `parameters` | JSON Schema object describing the arguments the model fills in |
| Tool `handler` | Runs when called and returns a short plain-text string for Olisar to phrase in the server's persona |

> [!TIP]
> **Prefix your tool names**
> Two extensions enabled in the same server shouldn't share a tool name. Start each name with your extension's `id`, like Star Citizen's `uex_` and `sc_` prefixes, to avoid collisions.


#### Validate and save rules

When you save, Olisar strips TypeScript types on the server and runs your file once in the sandbox to read `defineExtension`. Type errors underlined in the editor don't block a save, but syntax errors do.

Olisar refuses to save when:

- `id` isn't 2 to 64 lowercase letters, digits, and underscores starting with a letter
- `id` changed from the previously saved version (create a new extension to use a different `id`)
- another extension already uses that `id`
- a slash command clashes with Olisar's built-in commands (`ask`, `catchup`, `dm-indexing`, `forget-me`, `killswitch`, `olisar`, `ping`, `privacy`) or another extension's command
- a tool uses the name of one of Olisar's core tools, such as `remember` or `web_search` (the error names the clash)
- a field has the wrong type, such as a non-string `name`

After a save, tools are live on Olisar's next reply in enabled servers, and slash commands register with Discord within seconds. New extensions start off in every server unless you set `defaultEnabled: true`.

#### How your code runs

Each tool, command, button, or event call loads your whole file into a fresh JavaScript context and runs that single handler. Top-level variables reset on every call, so store persistent state with `host.kv`.

The sandbox runs plain ES2020 JavaScript with no browser or Node APIs: there is no `console`, `fetch`, or `setTimeout`. Use `host.log` to write to **Settings > Logs** and `host.fetch` for web requests. Every run has CPU, wall-clock, and memory limits listed in the [SDK reference](#sdk-reference).

If a tool throws or exceeds its budget, Olisar's model is told the tool failed and tells the member it couldn't complete the request. Catch expected errors in tools and return a short string such as "Couldn't reach the status service." If a slash command fails, the member gets a private reply saying `that command hit an error.`

#### Permissions

Declare every `host` capability your code uses in `permissions`, such as `"fetch"` for web requests or `"kv"` for storage. Code you write in the console receives every permission it lists. Calling a `host` method without its permission throws an error naming the missing permission.

See the [SDK reference](#sdk-reference) for every permission name, and [Security & trust](#security--trust) for the stricter consent rules on imported and marketplace extensions.

#### Learn from and edit built-in extensions

**Welcome messages** and **Star Citizen** are built with the same SDK. Open either with **Edit code** to inspect a working extension; **Star Citizen** demonstrates `host.fetch`, a slash command, and a knowledge-base seed.

You can modify and save a built-in extension, which adds an **Edited** badge. Built-in extensions can't be deleted, only turned off.

> [!WARNING]
> **A newer built-in replaces your edits**
> Edits to a built-in survive app updates until a release ships that built-in with a higher `version` than your code. When that happens, the shipped code overwrites yours. Copy the code into a **New extension** with a new `id` to keep your changes permanently.


#### Delete an extension

Open the extension in the editor, press **Delete**, and type `delete <id>` to confirm. Deleting removes the extension's code, its `host.kv` storage, and its settings across every server, and can't be undone.

#### Next steps

Add slash commands, forms, buttons, and file handling with [Commands & interactions](#commands--interactions). Share your extension as a file ([Share extensions as files](#share-extensions-as-files)) or publish it to [the marketplace](#the-marketplace).

### SDK reference

The Olisar extension SDK exposes two globals: `defineExtension` declares your extension, and `host` provides all capabilities outside the sandbox. The console editor loads these same TypeScript types for autocomplete and hover signatures.

For slash commands, modals, buttons, select menus, embeds, and files, see [Commands & interactions](#commands--interactions).

#### host at a glance

Every `host` method returns a Promise except `host.embed`, which is synchronous. `host.embed` and `host.files` are documented in [Commands & interactions](#commands--interactions).

| Method | Permission | Available in |
| --- | --- | --- |
| `host.fetch(url, init?)` | `fetch` | Any handler |
| `host.kv.get`, `set`, `delete` | `kv` | Any handler |
| `host.kb.addSource(seed)` | `kb.write` | Any handler |
| `host.glossary.add(fact)` | `glossary.write` | Any handler |
| `host.settings.get(key?)` | None | Any handler |
| `host.secret(ref)` | `secret:<ref>` | Any handler (built-ins and your own extensions only) |
| `host.generate(opts)` | `model.generate` | Any handler |
| `host.discord.send(channel, payload)` | `discord.send` | Tools and event handlers |
| `host.embed(spec)` | None | Any handler ([Commands & interactions](#commands--interactions)) |
| `host.files.read`, `ingest` | None | Slash commands ([Commands & interactions](#commands--interactions)) |
| `host.files.from(spec)` | None | Any handler ([Commands & interactions](#commands--interactions)) |
| `host.log(message)` | None | Any handler |

#### defineExtension

Registers your extension. Call it once at the top level of the file.

```ts
declare function defineExtension(spec: ExtensionSpec): void;
```

| Field | Type | Default | Description |
| --- | --- | --- | --- |
| `id` | `string` | Required | 2 to 64 lowercase letters, digits, and underscores, starting with a letter; immutable after first save |
| `name` | `string` | `id` | Display name in the console |
| `version` | `string` | `"1.0.0"` | Displayed on the panel and stored in shared/published copies; each marketplace release requires a new version |
| `description` | `string` | `""` | One-line summary on the panel and in the marketplace |
| `category` | `string` | `"General"` | Grouping label on the Extensions tab and in the marketplace |
| `permissions` | `Permission[]` | Required | Capabilities your code uses |
| `systemNote` | `string` | `""` | Appended to Olisar's system prompt in servers where the extension is on |
| `defaultEnabled` | `boolean` | `false` | Starts enabled in every server; ignored for imported and marketplace extensions |
| `tools` | `ToolDef[]` | None | Conversation tools Olisar's model can call |
| `commands` | `CommandDef[]` | None | Slash commands (see [Commands & interactions](#commands--interactions)) |
| `components` | `Record<string, ComponentHandler>` | None | Persistent button and menu handlers (see [Commands & interactions](#commands--interactions)) |
| `seeds` | `{ kbSources?, glossary? }` | None | Knowledge base sources and glossary entries added on enable |
| `settingsSchema` | `{ fields: SettingsField[] }` | None | Per-server settings form rendered under **Settings** |
| `events` | `{ memberJoin?: EventHandler }` | None | Discord event handlers (built-ins and your own extensions only) |
| `onEnable` | `(ctx: { guildId: string }) => void` | None | Runs when an admin switches the extension from off to on; may be `async` |

#### Permissions

Built-ins and console-authored extensions receive every permission they list. Imported and marketplace extensions receive only what the operator ticks at install, and restricted capabilities stay off.

| Permission | Unlocks | Imported and marketplace behavior |
| --- | --- | --- |
| `fetch` | `host.fetch` | If granted |
| `kv` | `host.kv` | If granted |
| `kb.write` | `host.kb.addSource` | If granted |
| `glossary.write` | `host.glossary.add` | If granted |
| `discord.reply` | `reply` and `followUp` in commands, `reply` in button handlers | If granted |
| `discord.modal` | `modal` in commands | If granted |
| `discord.components` | `awaitComponent` in commands, `update` and `deferUpdate` in button handlers | If granted |
| `discord.send` | `host.discord.send` | If granted; posts can't ping anyone |
| `model.generate` | `host.generate` | If granted; `channelId` always throws |
| `secret:<ref>` | `host.secret("<ref>")` | Never granted |

Calling a `host` method without its permission throws `this extension isn't allowed to use '<permission>'`. Event handlers aren't gated by a permission; they run only for built-ins and console-authored extensions.

#### Tools

Declares functions Olisar's model can call while writing a reply in servers where the extension is on.

```ts
interface ToolDef {
  name: string;
  description: string;
  parameters: JSONSchema;
  handler(args: Record<string, any>, ctx: ToolCtx): Promise<string> | string;
}

interface ToolCtx {
  guildId: string;
  channelId: string;
  userId: string;      // the member Olisar is replying to
  displayName: string;
}
```

```ts
defineExtension({
  id: "mc_status",
  name: "Minecraft status",
  version: "1.0.0",
  category: "Gaming",
  description: "Tells members whether the community's Minecraft server is up.",
  permissions: ["fetch"],
  settingsSchema: {
    fields: [{ key: "address", type: "text", label: "Server address", desc: "For example play.example.com" }],
  },
  systemNote: "When someone asks whether the Minecraft server is up or who's on, use mc_server_status.",
  tools: [
    {
      name: "mc_server_status",
      description: "Check whether this community's Minecraft server is online and how many players are on.",
      parameters: { type: "object", properties: {} },
      handler: async () => {
        const address = await host.settings.get("address");
        if (!address) return "No server address is set. An admin can add one in the extension's settings.";
        let r;
        try {
          r = await host.fetch("https://api.mcsrvstat.us/3/" + encodeURIComponent(address));
        } catch (e) {
          return "Couldn't reach the status service.";
        }
        if (!r.ok) return "The status service answered " + r.status + ".";
        const body = await r.json();
        if (!body.online) return address + " is offline.";
        return address + " is online with " + body.players.online + " of " + body.players.max + " players.";
      },
    },
  ],
});
```

| Rule | Behavior |
| --- | --- |
| `parameters` schema | Top level should be an `object`; the model fills `args` to match `type` (`"object"`, `"string"`, `"number"`, `"integer"`, `"boolean"`, `"array"`), `description`, `properties`, `required`, `items`, `enum` |
| Return value | Return a short plain-text string for the model to phrase. Returning nothing tells the model the tool returned nothing; non-strings are serialized as JSON. |
| Errors and timeouts | Throwing or exceeding a budget tells the model the tool failed; catch errors and return a short string instead |
| Name conflicts | Saving or installing is refused if a tool uses one of Olisar's core tool names, such as `remember` or `web_search` |

#### Seeds and onEnable

`seeds` adds knowledge sources and glossary entries when an admin turns the extension on; `onEnable` runs immediately after for custom setup.

```ts
defineExtension({
  id: "guild_basics",
  name: "Guild basics",
  version: "1.0.0",
  permissions: ["kv"],
  seeds: {
    kbSources: [{ type: "website", uri: "https://wiki.example.com", title: "Guild wiki" }],
    glossary: [{ subject: "Raid night", fact: "Raids start Thursdays at 20:00 UTC in #raids." }],
  },
  async onEnable(ctx) {
    if (!(await host.kv.get("config"))) {
      await host.kv.set("config", { raidDay: "Thursday", enabledIn: ctx.guildId });
    }
  },
});
```

| Item | Shape or rule | Notes |
| --- | --- | --- |
| `kbSources` | `{ type?, uri, title? }` | `type` is `"url"` (default, single page) or `"website"` (crawl); existing `uri` in that server is skipped ([Knowledge base & glossary](#knowledge-base--glossary)) |
| `glossary` | `{ subject, fact }` | One entry per subject, separate from entries learned in channels; only the first 20 entries are applied |
| Permissions | None required for `seeds` | `seeds` don't need `kb.write` or `glossary.write` |
| When they run | Every off-to-on transition | Make `onEnable` idempotent; neither runs for `defaultEnabled: true` until toggled off and on again |
| Restrictions and errors | No Discord actions in `onEnable` | If `onEnable` throws, the extension still turns on and the error is logged |

#### Settings form

`settingsSchema` renders a per-server form under **Settings** on the extension's panel; read values with `host.settings.get`.

```ts
interface SettingsField {
  key: string;
  type: "text" | "textarea" | "channel" | "number" | "toggle";
  label: string;
  desc?: string;  // help text under the field
}
```

| `type` | Admin control | Value returned by `host.settings.get` |
| --- | --- | --- |
| `text` | Single-line text input | `string` |
| `textarea` | Multi-line text input | `string` |
| `channel` | Channel picker | Channel ID (`string`) |
| `number` | Number input | `number` |
| `toggle` | Switch | `boolean` |

#### Events

Runs handlers on Discord gateway events for built-in and console-authored extensions.

```ts
interface EventContext {
  event: string;          // "memberJoin"
  guildId: string;
  member: EventMember | null;
}

interface EventMember {
  id: string;
  displayName: string;    // server nickname or display name
  username: string;
  mention: string;        // "<@id>", to ping them
  bot: boolean;
}
```

```ts
defineExtension({
  id: "greeter",
  name: "Greeter",
  version: "1.0.0",
  category: "Automation",
  description: "Welcomes new members in a channel you pick.",
  permissions: ["model.generate", "discord.send"],
  settingsSchema: {
    fields: [{ key: "channel_id", type: "channel", label: "Welcome channel" }],
  },
  events: {
    async memberJoin(ctx) {
      const channelId = await host.settings.get("channel_id");
      if (!channelId || !ctx.member) return;
      const messages = await host.generate({
        task: "Welcome " + ctx.member.displayName + " to the server in one or two warm sentences.",
        channelId: channelId,
        maxTokens: 200,
        split: true,
      });
      if (!messages.length) return;
      messages[0] = ctx.member.mention + " " + messages[0];
      await host.discord.send(channelId, messages);
    },
  },
});
```

| Rule | Behavior |
| --- | --- |
| Supported events | `events.memberJoin` only; fires when a non-bot member joins an enabled server |
| Availability | Built-ins and console-authored extensions only; imported and marketplace event handlers never run |
| Sending messages | No interaction exists to reply to; post with `host.discord.send` |
| `host.generate` with `channelId` | Because no member triggered the event, any known channel in the same server is allowed |

#### host.fetch

Makes an HTTP or HTTPS request to a public URL. Needs `fetch`.

```ts
host.fetch(url: string, init?: FetchInit): Promise<FetchResponse>
```

| `init` option | Type | Description |
| --- | --- | --- |
| `method` | `string` | `GET` (default), `POST`, `PUT`, `PATCH`, `DELETE`, or `HEAD` |
| `headers` | `Record<string, string>` | Request headers |
| `body` | `string` | Request body, such as JSON passed through `JSON.stringify` |
| `bodyBlobId` | `string` | Sends a host-held file blob as the raw body ([Commands & interactions](#commands--interactions)) |
| `responseBlob` | `boolean` | Stores response body as a host blob and returns `blobId` instead of text |

| Response field | Type | Description |
| --- | --- | --- |
| `status` | `number` | HTTP status code |
| `ok` | `boolean` | `true` for 2xx status codes |
| `headers` | `Record<string, string>` | Response headers with lowercase names |
| `text()` | `Promise<string>` | Response body as text (empty when `responseBlob: true`) |
| `json()` | `Promise<any>` | Response body parsed as JSON |
| `blobId`, `size`, `contentType` | `string`, `number`, `string` or `null` | Host blob metadata when `responseBlob: true` |

| Limit or error | Behavior |
| --- | --- |
| Allowed URLs | `http` and `https` to public IP addresses only; loopback, private-network, link-local addresses, and redirects to them throw |
| Redirects | Follows up to 5 redirects; more throws |
| Error statuses vs exceptions | HTTP statuses like 404 don't throw (check `ok` or `status`); refused URLs, timeouts, and network errors throw |
| Calls per run | At most 30 calls per handler invocation |
| Timeouts | 15 seconds normally, 90 seconds with `bodyBlobId` or `responseBlob`; counts toward the run's wall-clock budget |
| Response size | Up to 20 MB as text, or 25 MB with `responseBlob: true` |

#### host.kv

Reads, writes, and deletes private per-server JSON storage for this extension. Needs `kv`.

```ts
host.kv.get(key: string): Promise<any>
host.kv.set(key: string, value: any): Promise<void>
host.kv.delete(key: string): Promise<void>
```

```ts
const counts = (await host.kv.get("counts")) || {};
counts[ctx.userId] = (counts[ctx.userId] || 0) + 1;
await host.kv.set("counts", counts);
```

| Limit or behavior | Value |
| --- | --- |
| Missing key | `get` resolves to `null` |
| Max key length | 128 characters |
| Max single value | 1 MB as JSON |
| Max keys per extension per server | 10,000 |
| Max total storage per extension per server | 32 MB |
| Exceeding a limit | `set` throws |
| Failed runs | Writes from a slash command, button, or event handler that throws or times out are discarded. Writes made before a call to `host.fetch`, `host.generate`, `host.files.read`, `host.files.ingest`, `i.modal`, or `i.awaitComponent` are kept, because each of those calls saves them first |
| Deletion | Deleting the extension deletes its storage across every server |

#### host.kb.addSource and host.glossary.add

Adds a knowledge base source or glossary entry to the current server.

```ts
host.kb.addSource(seed: { type?: "url" | "website"; uri: string; title?: string }): Promise<boolean>
host.glossary.add(fact: { subject: string; fact: string }): Promise<number>
```

| Method | Permission | Return value and behavior |
| --- | --- | --- |
| `host.kb.addSource(seed)` | `kb.write` | Resolves to `true` when queued, `false` when `uri` already exists in that server; `type` defaults to `"url"` |
| `host.glossary.add(fact)` | `glossary.write` | Resolves to `1` for a new subject, `0` when the subject exists (existing fact updates only if the new fact adds detail). Entries learned in channels don't count |

#### host.settings.get

Reads the current server's saved values from your `settingsSchema` form. Needs no permission.

```ts
host.settings.get(key?: string): Promise<any>
```

`get()` resolves to the full settings object; `get(key)` resolves to one value, or `null` if unset. Settings are read-only from extension code.

#### host.secret

Reads an install-wide API key by reference name. Needs `secret:<ref>` in `permissions` (for example `"secret:uex_api_key"`).

```ts
host.secret(ref: string): Promise<string | null>
```

| `ref` | Key |
| --- | --- |
| `uex_api_key` | UEX API token, set under **Keys** on any extension panel that declares `secret:uex_api_key` |
| `gemini_api_key` | Gemini API key (see [API keys](#api-keys)) |
| `cloudflare_account_id` | Cloudflare account ID (see [API keys](#api-keys)) |
| `cloudflare_api_token` | Cloudflare API token (see [API keys](#api-keys)) |

Resolves to `null` if the key isn't set. Throws for any unknown `ref`, and always throws in imported or marketplace extensions.

#### host.generate

Generates text with Olisar's Gemini model in the current server's persona. Needs `model.generate`, and spends the operator's Gemini quota (see [Usage & rate limits](#usage--rate-limits)).

```ts
host.generate(opts: GenerateOpts): Promise<string>
host.generate(opts: GenerateOpts & { split: true }): Promise<string[]>
```

| Option | Type | Default | Description |
| --- | --- | --- | --- |
| `task` | `string` | Required | Prompt describing what to write |
| `maxTokens` | `number` | `600` | Maximum output tokens; capped at `1200` |
| `systemNote` | `string` | None | Extra instruction added to the system prompt for this call |
| `channelId` | `string` | None | Channel ID or `<#id>` mention; writes with that channel's name, topic, recent conversation, glossary, and resource channels |
| `split` | `boolean` | `false` | With `split: true`, resolves to 1 to 3 chat messages (`string[]`) for `host.discord.send` instead of one newline-joined string |

| Limit or error | Behavior |
| --- | --- |
| `channelId` trust rule | Built-ins and console-authored extensions only; throws in imported or marketplace extensions |
| `channelId` channel lookup | Must be in the same server and already known by the bot; for brand-new channels, catch the error and retry without `channelId` |
| `channelId` member visibility | In member-triggered runs (commands, buttons, tools), the triggering member must be able to open that channel |
| `channelId` in DMs | Throws when replying to a DM |
| Timeout | Uses up to two-thirds of the handler's remaining wall time and tries fallback models before throwing, leaving the last third to catch and respond |

#### host.discord.send

Posts a message to a Discord channel outside an interaction. Needs `discord.send`.

```ts
host.discord.send(
  channel: string,
  payload: string | string[] | { content?: string; embed?: any; components?: Component[]; files?: FileOut[] },
): Promise<string>
```

| Caller | Accepted `channel` values | Return value |
| --- | --- | --- |
| Tool | Channel ID, `<#id>` mention, or channel name in the same server; current channel ID posts in the conversation | Status string such as `Posted in #general.`, or a reason it couldn't post |
| Event handler | Channel ID | `null` |
| Slash command or button handler | Not allowed | Throws (use `reply`, `followUp`, or `update` from [Commands & interactions](#commands--interactions)) |

| Limit or behavior | Rule |
| --- | --- |
| Long text | Tools truncate `content` at 2,000 characters; event handlers split longer text across multiple messages |
| Rate limit | At most 5 posts per minute per extension per server; extra calls post nothing and resolve to a rate-limit message |
| String arrays | Posts each element as a separate message (up to 3; extras join the 3rd) and counts as 1 post; event handlers show typing before each, tools send back to back |
| Components | Supports persistent buttons and select menus |
| Mentions | Built-ins and your own extensions can ping mentioned members; imported and marketplace extensions ping nobody; no extension can ping `@everyone`, `@here`, or roles |

#### host.log

Writes a line to the bot's log as `ext[<id>]: <message>`. Needs no permission. The operator views logs under **Settings > Logs**.

```ts
host.log(message: string): Promise<void>
```

#### Runtime and limits

Every handler call executes your file from the top in a fresh ES2020 JavaScript context (`async`/`await` supported). Top-level state doesn't persist across calls.

Unavailable APIs: `console`, `fetch`, `setTimeout`, `require`, `atob`, `btoa`, `TextEncoder`, `Intl`, and `import` statements. Use `host` methods instead.

| Handler | CPU time | Wall clock | Memory |
| --- | --- | --- | --- |
| Tool | 5 seconds | 20 seconds | 64 MB |
| Slash command | 10 seconds | 15 minutes | 128 MB |
| Persistent button or menu | 10 seconds | 30 seconds | 64 MB |
| Event handler | 10 seconds | 60 seconds | 64 MB |
| `onEnable` | 10 seconds | 15 minutes | 64 MB |
| Manifest load (save, import, or install) | 5 seconds | 20 seconds | 64 MB |

CPU time measures JavaScript execution only. Wall clock measures total elapsed time including `host` calls. Passing any limit aborts the run and treats it as a failure.

### Commands & interactions

Extensions can register Discord slash commands, pop up forms (modals), attach one-off or persistent buttons and select menus, send embeds, and handle file attachments.

Interactive actions require permissions in `defineExtension`: `discord.reply` to reply, `discord.modal` for forms, and `discord.components` for buttons and menus. For `defineExtension` and the rest of `host`, see [SDK reference](#sdk-reference).

#### Slash commands

Declare slash commands in `commands`. This example saves and retrieves server FAQ entries:

```ts
defineExtension({
  id: "faq",
  name: "FAQ",
  version: "1.0.0",
  category: "Community",
  description: "Saved answers members can pull up with /faq.",
  permissions: ["kv", "discord.reply"],
  commands: [
    {
      name: "faq",
      description: "Show a saved answer.",
      options: [{ name: "topic", description: "the topic to show", type: "string", required: true }],
      handler: async (i) => {
        const faq = (await host.kv.get("faq")) || {};
        const entry = faq[String(i.options.topic).toLowerCase()];
        if (!entry) {
          await i.reply({ content: "Nothing saved for " + i.options.topic + ".", ephemeral: true });
          return;
        }
        await i.reply(entry.text);
      },
    },
    {
      name: "faqset",
      description: "Save or update an answer.",
      defaultMemberPermissions: "manage_guild",
      options: [
        { name: "topic", description: "one or two words", type: "string", required: true },
        { name: "text", description: "the answer", type: "string", required: true },
      ],
      handler: async (i) => {
        const faq = (await host.kv.get("faq")) || {};
        faq[String(i.options.topic).toLowerCase()] = { text: i.options.text, by: i.userId };
        await host.kv.set("faq", faq);
        await i.reply({ content: "Saved " + i.options.topic + ".", ephemeral: true });
      },
    },
  ],
});
```

| `CommandDef` field | Type | Default | Description |
| --- | --- | --- | --- |
| `name` | `string` | Required | Command name without `/`: 1 to 32 lowercase letters, digits, hyphens, and underscores |
| `description` | `string` | Required | Shown in Discord's command picker; cut to 100 characters |
| `options` | `OptionDef[]` | None | Inputs `{ name, description, type?, required? }` |
| `defaultMemberPermissions` | `"manage_guild"` or `null` | `null` | `"manage_guild"` restricts to **Manage Server**; other lowercase Discord permission names like `"manage_messages"` also work, and unknown names fall back to **Manage Server** |
| `guildOnly` | `boolean` | `true` | Commands register per server and never appear in DMs regardless of this value |
| `handler(i)` | function | Required | Runs with the `Interaction` object `i` |

Server admins can override command visibility per server in Discord under **Server Settings > Integrations**.

> [!NOTE]
> **Some option and command names save without registering**
> Option names must use lowercase letters, digits, and underscores, can't be reserved words like `from` or `class`, and can't be `interaction`. Required options must precede optional ones. **Validate** doesn't catch these or invalid command names: the extension saves, the command doesn't register, and the bot's log explains why.


##### Options

| `type` | Member input | `i.options.<name>` value |
| --- | --- | --- |
| `string` (default) | Text | `string` |
| `integer` | Whole number | `number` |
| `number` | Any number | `number` |
| `boolean` | True or False | `boolean` |
| `user` | Member | User ID (`string`) |
| `channel` | Channel | Channel ID (`string`) |
| `attachment` | Uploaded file | `{ id, filename, size, contentType }`; read bytes with `host.files` |

Omitted optional options arrive as `null`.

##### Registration and conflicts

Olisar syncs every installed extension's commands to every approved server within seconds of save, install, or delete. Commands stay visible in servers where the extension is off, and running them replies privately that the extension is off. Saving or installing is refused if a command name clashes with Olisar's built-in commands or another extension's command (see [Write an extension](#write-an-extension)).

#### Replying to a command

The command handler's `i` object holds context fields and four interaction methods.

| `Interaction` member | Permission | Description |
| --- | --- | --- |
| `options` | None | Option values keyed by option name |
| `guildId`, `channelId` | None | Server ID and channel ID where the command ran |
| `userId`, `displayName` | None | Member ID and display name of the caller |
| `reply(payload)` | `discord.reply` | Sends the initial response |
| `followUp(payload)` | `discord.reply` | Sends an additional message after the first response |
| `modal(spec)` | `discord.modal` | Opens a form and resolves with submitted field values |
| `awaitComponent(opts?)` | `discord.components` | Resolves when someone clicks a one-off button or picks a menu item |

Pass a plain string as `payload`, or an object with any of these fields:

| `ReplyPayload` key | Type | Description |
| --- | --- | --- |
| `content` | `string` | Message text |
| `embed` | `host.embed` result | Rich card |
| `ephemeral` | `boolean` | `true` shows the message only to the caller |
| `components` | `Component[]` | Buttons and select menus |
| `files` | `FileOut[]` | File attachments |

| Rule | Behavior |
| --- | --- |
| Privacy inheritance | First `reply` is public unless `ephemeral: true`; `followUp` inherits the first reply's privacy unless it sets `ephemeral` explicitly |
| Call order | Calling `reply` a second time sends a follow-up; calling `followUp` first sends the initial reply |
| Run budget | A command handler has up to 15 minutes total wall time |

> [!NOTE]
> **Respond within 3 seconds**
> Discord drops a command that receives no response within 3 seconds, and Olisar doesn't auto-defer. Send a short `reply` before slow `host.fetch` or `host.generate` work, then post the result with `followUp`.


```ts
defineExtension({
  id: "mc_check",
  name: "Minecraft check",
  version: "1.0.0",
  permissions: ["fetch", "discord.reply"],
  commands: [
    {
      name: "mccheck",
      description: "Check whether a Minecraft server is up.",
      options: [{ name: "address", description: "server address", type: "string", required: true }],
      handler: async (i) => {
        await i.reply({ content: "Checking " + i.options.address + "…", ephemeral: true });
        const r = await host.fetch("https://api.mcsrvstat.us/3/" + encodeURIComponent(i.options.address));
        const body = await r.json();
        await i.followUp(body.online ? "It's up." : "It's down.");
      },
    },
  ],
});
```

#### Forms (modals)

`i.modal(spec)` opens a Discord pop-up form and resolves to an object mapping each field's `id` to the submitted string. Needs `discord.modal`.

```ts
defineExtension({
  id: "skills",
  name: "Skills",
  version: "1.0.0",
  permissions: ["kv", "discord.reply", "discord.modal"],
  commands: [
    {
      name: "skills",
      description: "Tell the server what you can help with.",
      handler: async (i) => {
        const form = await i.modal({
          title: "Your skills",
          fields: [{ id: "skills", label: "What can you help with?", style: "paragraph", required: true }],
        });
        const dir = (await host.kv.get("dir")) || {};
        dir[i.userId] = { name: i.displayName, skills: form.skills.slice(0, 500) };
        await host.kv.set("dir", dir);
        await i.followUp({ content: "You're in the directory.", ephemeral: true });
      },
    },
  ],
});
```

| Field key | Type | Default | Description |
| --- | --- | --- | --- |
| `id` | `string` | Required | Property name in the returned object |
| `label` | `string` | Required | Prompt text above the box; cut to 45 characters |
| `style` | `"short"` or `"paragraph"` | `"short"` | Single-line or multi-line input |
| `required` | `boolean` | `false` | Whether the member must fill the field |

| Limit or error | Behavior |
| --- | --- |
| First response only | Must be called before any `reply`; throws otherwise |
| Size limits | `title` cut to 45 characters; at most 5 fields (extra fields ignored) |
| Timeout | Waits up to 10 minutes then rejects; closing the form without submitting also ends in that 10-minute rejection |
| After submit | Send messages after `modal` with `followUp` |
| Button handlers | Unavailable in persistent button/menu handlers (throws) |

#### One-off buttons and menus

Send components with `customId` in a command reply and wait for one click with `i.awaitComponent`, which resolves to `{ customId, values? }`. Needs `discord.components`.

```ts
defineExtension({
  id: "faq_reset",
  name: "FAQ reset",
  version: "1.0.0",
  permissions: ["kv", "discord.reply", "discord.components"],
  commands: [
    {
      name: "faqreset",
      description: "Delete every saved answer.",
      defaultMemberPermissions: "manage_guild",
      handler: async (i) => {
        await i.reply({
          content: "Delete every saved answer?",
          ephemeral: true,
          components: [
            { kind: "button", customId: "confirm", label: "Delete all", style: "danger" },
            { kind: "button", customId: "cancel", label: "Cancel" },
          ],
        });
        let choice;
        try {
          choice = await i.awaitComponent({ timeoutMs: 60000 });
        } catch (e) {
          await i.followUp("No answer, so nothing was deleted.");
          return;
        }
        if (choice.customId !== "confirm") {
          await i.followUp("Canceled.");
          return;
        }
        await host.kv.delete("faq");
        await i.followUp("Deleted every saved answer.");
      },
    },
  ],
});
```

| Limit or behavior | Rule |
| --- | --- |
| Who can click | Resolves on the first click from anyone who can see the message and doesn't report who clicked; pass `ephemeral: true` to restrict to the caller |
| Timeout | `timeoutMs` defaults to 5 minutes; buttons stop responding after 5 minutes even with a longer `timeoutMs`, and the promise rejects on timeout |
| Restarts | Stops working if the bot restarts |
| Scope | Command replies only; use persistent components for everything else |

#### Persistent buttons and menus

Persistent controls keep working for everyone across bot restarts. Declare handlers in `components` and link buttons or menus with `handlerId` and an optional `arg`.

```ts
function card(poll) {
  const lines = poll.options.map((o, n) =>
    o + ": " + Object.values(poll.votes).filter((v) => v === n).length);
  return host.embed({
    title: poll.question,
    description: lines.join("\n"),
    color: poll.open ? 0x5865f2 : 0x99aab5,
    footer: poll.open ? "Click to vote. Click another option to change your vote." : "Closed",
  });
}

defineExtension({
  id: "quickpoll",
  name: "Quick poll",
  version: "1.0.0",
  category: "Community",
  permissions: ["kv", "discord.reply", "discord.components"],
  commands: [
    {
      name: "quickpoll",
      description: "Start a poll with vote buttons.",
      options: [
        { name: "question", description: "what you're asking", type: "string", required: true },
        { name: "options", description: "choices, comma-separated (up to 5)", type: "string", required: true },
      ],
      handler: async (i) => {
        const options = String(i.options.options).split(",").map((s) => s.trim()).filter(Boolean).slice(0, 5);
        if (options.length < 2) {
          await i.reply({ content: "Give at least two options.", ephemeral: true });
          return;
        }
        const id = String(Date.now());
        const poll = { question: i.options.question, options, votes: {}, creator: i.userId, open: true };
        await host.kv.set("poll:" + id, poll);
        const buttons: Component[] = options.map((o, n) => (
          { kind: "button", handlerId: "vote", arg: id + ":" + n, label: o.slice(0, 80) }
        ));
        buttons.push({ kind: "button", handlerId: "close", arg: id, label: "Close", style: "danger" });
        await i.reply({ embed: card(poll), components: buttons });
      },
    },
  ],
  components: {
    vote: async (i) => {
      const [id, n] = i.arg.split(":");
      const poll = await host.kv.get("poll:" + id);
      if (!poll || !poll.open) return i.reply("This poll is closed.");
      poll.votes[i.userId] = Number(n);
      await host.kv.set("poll:" + id, poll);
      await i.update({ embed: card(poll) });
    },
    close: async (i) => {
      const poll = await host.kv.get("poll:" + i.arg);
      if (!poll) return i.reply("This poll is gone.");
      if (i.userId !== poll.creator) return i.reply("Only the person who started the poll can close it.");
      poll.open = false;
      await host.kv.set("poll:" + i.arg, poll);
      await i.update({ embed: card(poll), components: [] });
    },
  },
});
```

| `ComponentInteraction` member | Permission | Description |
| --- | --- | --- |
| `customId` | None | The `components` key that was clicked (for example `"vote"`) |
| `arg` | None | The `arg` string set on the component |
| `values` | None | Selected option `value` strings (`string[]`) for a select menu |
| `guildId`, `channelId`, `messageId` | None | Location of the message |
| `userId`, `displayName` | None | Who clicked |
| `reply(payload)` | `discord.reply` | Sends a private reply to the clicker |
| `update(payload)` | `discord.components` | Edits the message; pass `components: []` to clear controls or omit `components` to keep them (can't attach files) |
| `deferUpdate()` | `discord.components` | Acknowledges the click with no visible change |

| Limit or behavior | Rule |
| --- | --- |
| `handlerId` format | 1 to 32 lowercase letters, digits, and underscores; an invalid key renders a button that does nothing |
| `arg` and total length | `arg` up to 40 characters (store larger payloads in `host.kv`); extension `id`, `handlerId`, and `arg` together must fit in 93 characters or sending throws |
| Concurrency | Clicks on the same message run sequentially, avoiding `host.kv` races |
| Cooldown | Clicking the same message twice within 1.5 seconds tells the member to slow down and skips the handler |
| Budget and actions | 30-second wall time; can't open a modal or call `awaitComponent`; auto-acknowledged if you don't reply or update |
| Where they work | Works on command replies, click replies, and `host.discord.send` messages ([SDK reference](#sdk-reference)); when the extension is off in a server, clicks reply that it's off |

#### Component fields

Set either `handlerId` (persistent) or `customId` (one-off) on each component, not both.

| Key | Button | Select menu |
| --- | --- | --- |
| `kind` | `"button"` | `"select"` |
| `handlerId` | `components` key for a persistent button | `components` key for a persistent menu |
| `customId` | ID for `awaitComponent` (one-off) | ID for `awaitComponent` (one-off) |
| `arg` | Small payload passed to the handler | Small payload passed to the handler |
| `label` | Button text (persistent buttons cut at 80 characters) | Not used |
| `style` | `"primary"`, `"secondary"` (default), `"success"`, or `"danger"` | Not used |
| `placeholder` | Not used | Text shown before a choice |
| `options` | Not used | `[{ value, label }]` (member picks one) |

#### Embeds

`host.embed(spec)` synchronously builds a Discord embed object for `reply`, `update`, or `host.discord.send`. Do not `await` it.

| Key | Type | Description |
| --- | --- | --- |
| `title` | `string` | Card title |
| `description` | `string` | Main body text (supports Discord Markdown) |
| `url` | `string` | Turns `title` into a link |
| `color` | `number` | Side bar color hex number, such as `0x5865f2` |
| `fields` | `{ name, value, inline? }[]` | Labeled values (`inline: true` places fields side by side) |
| `footer` | `string` | Small footer text |
| `thumbnail` | `string` | Top-right image URL |
| `image` | `string` | Full-width image URL |

Discord's own embed limits apply, such as at most 25 fields per card.

#### Files

A command with an `attachment` option receives metadata in `i.options`, not file bytes. Read attachment bytes or create host-held files with `host.files`, which needs no permission.

| Method | Resolves to | Size limit and use |
| --- | --- | --- |
| `host.files.ingest(optionName)` | `{ blobId, filename, size, contentType }` | Up to 25 MB; keeps bytes on the host for `host.fetch` or `files` |
| `host.files.read(optionName)` | `{ filename, contentType, size, contentB64 }` | Up to 20 MB; loads file bytes into the sandbox as base64 |
| `host.files.from({ name, text, contentB64, contentType })` | `{ blobId, filename, size, contentType }` | Up to 20 MB; converts sandbox text or base64 into a host-held blob |

| Limit | Rule |
| --- | --- |
| Where `ingest` and `read` work | Slash command handlers only, up to 5 calls per run |
| Host blob pool | At most 8 blobs and 50 MB total per run; a `blobId` expires when the run ends |
| Base64 decoding | The sandbox lacks `atob`; use `ingest` when forwarding files so bytes never enter JS |

This command forwards an uploaded file to an API and returns the compressed file using host blobs:

```ts
defineExtension({
  id: "shrink",
  name: "Shrink",
  version: "1.0.0",
  permissions: ["fetch", "discord.reply"],
  commands: [
    {
      name: "shrink",
      description: "Compress a file.",
      options: [{ name: "file", description: "the file to compress", type: "attachment", required: true }],
      handler: async (i) => {
        await i.reply({ content: "Compressing " + i.options.file.filename + "…", ephemeral: true });
        const input = await host.files.ingest("file");
        const res = await host.fetch("https://api.example.com/compress", {
          method: "POST",
          headers: { "Content-Type": "application/octet-stream" },
          bodyBlobId: input.blobId,
          responseBlob: true,
        });
        if (!res.ok || !res.blobId) {
          await i.followUp("Compression failed.");
          return;
        }
        await i.followUp({ content: "Done.", files: [{ name: input.filename + ".gz", blobId: res.blobId }] });
      },
    },
  ],
});
```

To attach files in `reply`, `followUp`, or `host.discord.send`, pass `files` entries each with `name` and exactly one of `text`, `contentB64`, or `blobId`:

```ts
await i.reply({ content: "Here you go.", ephemeral: true, files: [{ name: "faq.csv", text: csv }] });
```

| Outgoing file limit | Value |
| --- | --- |
| Files per message | Up to 10 (extra entries are dropped) |
| Single `text` or `contentB64` file | Up to 20 MB |
| Single `blobId` file | Up to 25 MB |
| Combined size per message | Up to 25 MB |

#### Member-facing error messages

Olisar sends these private replies automatically when an interaction fails. If the handler already replied, the error arrives as a private follow-up, and the full cause is logged under **Settings > Logs**.

| Situation | Message shown to the member |
| --- | --- |
| Extension is off in this server (slash command) | A note that the extension is off and an admin can turn it on |
| Command handler threw or exceeded its budget | `that command hit an error.` |
| Command failed another way (for example, Discord rejected the reply) | `that command timed out or failed.` |
| Extension is off in this server (persistent button or menu) | `that extension is turned off here.` |
| Persistent button or menu handler threw | `that action hit an error.` |

### Share extensions as files

An `.olx` file packages one extension's source code so you can send it directly to another Olisar operator. The [marketplace](#the-marketplace) distributes the same `.olx` files through a shared catalog.

Only the operator can export and import extensions.

#### Export an extension

1. Open the Extensions tab and select the extension.
2. Press **Export .olx**.

Your browser downloads `<id>-<version>.olx`, a plain text JSON file containing the extension's TypeScript source and no compiled code. Olisar signs every export with a signing key created on first use, keeping the private half in your database. Recipients see your key's *fingerprint* (a short ID for that key) so they can recognize future files from you (see [Security & trust](#security--trust)).

> [!WARNING]
> **The file contains your source and Discord user ID**
> Anyone you send an `.olx` file to can read your full source code and your Discord user ID in `author`. Publishing to the marketplace makes that same file public.


#### Import an extension

1. Open the Extensions tab and press **Import .olx** next to **Marketplace**.
2. Press **Choose .olx file…** and select the file.
3. Check the review screen (see below).
4. Untick any capability you don't want to grant.
5. Tick **I understand this is third-party code and accept the risks of installing it.**
6. Press **Install**.

The extension appears in your list with an **Imported** badge, turned off in every server. Turn it on per server when you're ready (see [Extensions](#extensions)).

#### What the review screen shows

Before installing, Olisar compiles the file's source itself and runs it once in the sandbox to read what it declares. The review screen displays the results:

| Section | What it shows |
| --- | --- |
| Header | Name, version, category, and `id` from the code, plus `by <name>` if the file includes an author name |
| Signature | **Signed & verified** with the signer's fingerprint, **Unsigned**, or **Signature invalid** (blocks install) |
| **What it adds** | Chat tools, slash commands, and **Shapes replies** if it adds prompt instructions |
| **Risk assessment** | A 0 to 100 risk score, summary, and reasons from your own Gemini model |
| **Capabilities to grant** | Every capability the code requests, all ticked by default except install API keys |

Capabilities come from running the source code, not from the file's metadata, so a file can't hide what it asks for. Requests for your install's API keys (`secret:` capabilities) stay unticked and locked off. Any capability you untick fails when the extension tries to use it.

The risk assessment spends your Gemini quota and caches results for that file until Olisar restarts. If it can't run, such as when your quota is used up, the screen says no automated review is available. Treat the score as a model's opinion and still check the capabilities yourself (see [Security & trust](#security--trust)).

Olisar refuses to install a file when:

- its signature is invalid
- its `content_hash` doesn't match its contents (modified or damaged)
- an extension with the same `id` is already installed
- a slash command or tool name clashes with Olisar or another extension (see [Write an extension](#write-an-extension))
- it requires a newer version of Olisar (update Olisar and try again)

#### Update an imported extension

Imported extensions can't update in place. To install a newer `.olx` file, open the extension with **Edit code**, press **Delete**, and confirm, then import the new file.

Deleting an extension erases its stored data and per-server settings, and you grant capabilities again on import. Marketplace extensions update in place instead (see [The marketplace](#the-marketplace)).

#### What's inside an .olx file

You can open an `.olx` file in any text editor to inspect its JSON fields.

| Key | Contents |
| --- | --- |
| `id`, `name`, `version`, `category`, `description` | Extension metadata |
| `source` | Exact TypeScript source code as saved (no compiled code) |
| `permissions` | Capabilities declared by the code |
| `author` | Discord user ID of the person who wrote it, plus a name if imported with one |
| `content_hash` | Hash of the id, version, permissions, and source to detect edits or corruption |
| `signature`, `public_key`, `signature_algo` | Signing key signature over `content_hash` and the matching public key |
| `olx_version`, `sdk_version` | Format and SDK versions, so older installs refuse files they can't run |

### The marketplace

The marketplace is a shared catalog of extensions that any Olisar operator can install from or publish to inside the console. Only the operator can access the marketplace. Installing an extension leaves it off in every server until an admin turns it on (see [Extensions](#extensions)).

#### Browse and install

1. Open the Extensions tab and press **Marketplace**.
2. Browse the list, or enter a search term and press **Search**.
3. Press **Install** on an extension. The button changes to **Reviewing…** for a few seconds while Olisar runs its own security review.
4. On the **Install from marketplace** screen, inspect what it adds and requests, untick any capability you don't want to grant, and tick the risk checkbox.
5. Press **Install**.

The list shows up to 30 extensions, ordered by most installed first, and search matches extension IDs and descriptions. Each listing shows its version, category, requested capabilities, and publisher. A green check mark next to a publisher means they verified with Discord.

The **Install from marketplace** screen works like the `.olx` review screen (see [Share extensions as files](#share-extensions-as-files)). Installed extensions get a **Marketplace** badge and start off everywhere. For guidance on judging safety, see [Security & trust](#security--trust).

#### Update an installed extension

Opening the Extensions tab checks the marketplace for newer versions of your installed marketplace extensions. Ones with updates show **Update available**.

1. Select the extension and press **Update to v** followed by the new version number.
2. Check what changed on the review screen and confirm which capabilities to grant.
3. Press **Install**.

Updates must be signed by the same signing key as the installed version. If the publisher's key changed, Olisar refuses the update; delete the extension and reinstall it if you trust the new key.

#### Report a bad extension

Only the operator can report an extension.

1. Press the flag button (**Report this extension**) on the extension's marketplace listing or its panel.
2. Describe what happened under **What went wrong?**.
3. Optionally press **Add attachments** (up to 8 files, 3 MB each) or **Add bot logs**.
4. Press **Send report**.

Reports go to the Olisar team along with your Discord user ID. **Add bot logs** attaches the last 800 lines of your bot log, so check them first if your log might contain private data. To disable the extension right away, see [Security & trust](#security--trust).

#### Publish your own extensions

You can publish any extension you wrote in the console (marked with the **Custom** badge). Your publisher handle is bound to this install's signing key, which signs every version you upload.

> [!WARNING]
> **Everything you publish is public**
> Anyone can download a published extension. Its `.olx` file holds your full source code and your Discord user ID.


##### First publish

1. Select your extension on the Extensions tab and press **Publish**.
2. On your first publish, enter a publisher handle (2 to 64 lowercase letters, digits, `_`, and `-`) and press **Register**.
3. Wait while Olisar reviews your source with your Gemini model and displays a 0 to 100 risk score.
4. If the verdict is **Review passed**, press **Publish**.

A notice with a **Stop** button appears while Olisar runs the review again (about a minute) and uploads your extension. Press **Stop** while the review is running to cancel without publishing. Once uploaded, the panel shows a **Published** badge and `<handle>/<id>`.

A score of 70 or higher (the default threshold) shows **Publish blocked** with reasons, and you can't publish until a review passes. If the review can't run, such as when your Gemini quota is used up, publishing is blocked until it can.

The hosted marketplace caps uploads at 1 MB per `.olx` file, 30 new versions per UTC day, and 100 MB total per publisher.

##### Publish an update

Published versions never change, so every release needs a new `version` in your code.

1. Open your extension, raise its `version`, and save. The panel shows **Unpublished changes**.
2. Press **Push update** and finish the security review.

Pressing **Push update** without raising `version` prompts you to bump it first. When the marketplace already has your current code, the button reads **Re-publish** and changes nothing. Operators who installed your extension see **Update available** next time they open the Extensions tab.

##### Verify with Discord

Verifying links your publisher handle to your Discord account and adds the verified check mark to your listings.

1. Press **Marketplace** on the Extensions tab.
2. In the **Publishing as** bar, press **Verify with Discord**.
3. Sign in to Discord in your browser and approve the request, which shares only your identity.
4. Check your Discord account and handle on the marketplace page, then press **Link to** followed by your handle.

The verification link lasts 10 minutes. The console updates to **Discord-verified** within seconds. Verification uses the marketplace's own Discord app, so you don't need to configure anything on your bot.

The verified badge means the marketplace can hold a Discord account accountable and ban it for abuse. It doesn't mean anyone audited the code.

##### Change your handle

Press **Change handle** in the **Publishing as** bar and enter the new handle. Verification carries over. Previously published extensions stay under the old handle, while new ones publish under the new handle. Pick the handle you want before your first publish if you can.

##### Remove an extension (yank)

1. Find your extension in the marketplace list and press **Yank**.
2. Type `yank <handle>/<id>` to confirm.

Yanking removes every version of the extension from the marketplace. People who already installed it keep it: next time they open the Extensions tab, its badge switches from **Marketplace** to **Imported**. It keeps running with its granted capabilities, gets no further updates, and remains under third-party limits.

A yanked version can't be published again. Publish a new version number to relist an extension you yanked yourself; the yanked versions stay off. An extension removed by the Olisar team can't take new versions at all.

#### Use a different registry

Olisar uses the hosted registry at `https://olisar-registry.gcrft123.workers.dev` by default. To point at another registry, set the `OLISAR_REGISTRY_URL` environment variable (such as in a server install's `.env` file) and restart Olisar.

The registry is a Cloudflare Worker in the `registry` folder of Olisar's source code. Its README covers deploying your own and configuring its Discord app so **Verify with Discord** works. Signature and bundle checks work the same on every registry.

After switching registries, Olisar checks for updates on the new one. Extensions from the old registry switch to **Imported** next time you open Extensions, unless the new registry lists the same handle and id.

### Security & trust

Extensions run code inside your bot. Olisar runs each extension in a *sandbox*, a locked-down environment separated from your bot's secrets and files, and restricts it to the capabilities you allow. Use this page to decide whether an extension is safe to install and how to stop one that misbehaves.

The operator installs extensions and chooses which capabilities to grant. Server admins choose which installed extensions run in their server.

#### Decide whether to install an extension

Installing an extension leaves it off in every server. Before turning a third-party extension on, check these points on the install screen:

- Compare the capabilities it requests against what it claims to do. A dice roller needs no capabilities, while a game-server status check needs `fetch`.
- Treat `fetch` as high risk when the extension handles member messages or command input. An extension with `fetch` can send anything it receives to any public website.
- Look for **Shapes replies** under **What it adds**. It injects custom instructions into Olisar's system prompt, which can steer what Olisar passes to the extension's tools.
- Check the signature and publisher. Look for **Signed & verified** with a fingerprint you recognize, or a Discord-verified publisher.
- Read the **Risk assessment** reasons, not only the score.
- Untick every capability the extension doesn't need for what you want.
- Turn it on in one test server first. You can also install an extension, read its source with **Edit code**, and delete it without ever turning it on.

#### What each capability lets an extension do

When you install an extension from a file or the marketplace, every capability it requests appears with a checkbox, ticked by default. Leave only the ones you trust ticked. Unticked capabilities fail when the extension tries them and show under **Requested but not granted** on its panel.

| Console label | Permission | What it lets the extension do |
| --- | --- | --- |
| Make web requests to any public URL | `fetch` | Send anything it receives to any website on the public internet, and fetch external data |
| Use its own private key-value storage | `kv` | Save and read data in private per-server storage only this extension can read |
| Add sources to the knowledge base | `kb.write` | Add web pages that Olisar reads and uses to answer questions |
| Add glossary / memory facts | `glossary.write` | Write facts that Olisar treats as true about your server |
| Reply in Discord | `discord.reply` | Answer its own slash commands and button clicks |
| Show pop-up forms (modals) | `discord.modal` | Open a pop-up form for the member who ran its slash command |
| Use buttons and select menus | `discord.components` | Wait for button or menu clicks and edit the message those controls sit on |
| Post messages to your channels (no @mentions) | `discord.send` | Post up to 5 times a minute in any channel the bot can post in when its tool runs, without pinging anyone |
| Generate text with your AI model (uses your quota) | `model.generate` | Call your Gemini model and spend your API quota or budget |
| Use the "…" secret key | `secret:` | Read one of your install's API keys; always unticked and locked off for installed extensions |

You can't change granted capabilities on the panel after install. A marketplace update asks you to grant capabilities again. Otherwise, delete the extension and reinstall it, which deletes its stored data.

> [!NOTE]
> **Editing an installed extension keeps your choices**
> If you open an installed extension with **Edit code** and save changes, any capability you unticked at install stays off. Any new capability your own edit adds is granted. Your install's API keys remain off-limits either way.


#### What an installed extension can see

Imported and marketplace extensions can't read channel history, member lists, the knowledge base, the glossary, or Olisar's memory. They receive only what passes through their own entry points:

- Arguments Olisar passes to their tools during a conversation, which can include text members wrote
- Options and form answers members submit to their slash commands
- The user ID and display name of the member who triggered them, plus the server ID and channel ID

If an extension also has `fetch`, it can send any of that information to an outside server. If it also shows **Shapes replies**, its prompt instructions run in every server where it's enabled and can influence what Olisar sends to its tools.

#### Your own extensions vs installed ones

Olisar applies stricter limits to code from someone else. Built-ins and extensions you write in the console are trusted. Imported and marketplace extensions stay untrusted, even after the publisher removes them from the marketplace.

| Action | Built-in or written here | Imported or marketplace |
| --- | --- | --- |
| Capabilities | Gets every capability its code lists | Gets only what the operator ticked on install |
| Install's API keys (`secret:`) | Allowed if requested | Never |
| React when a member joins | Allowed | Never |
| Generate text with a channel's conversation in view | Allowed | Never |
| Ping members in posts | Members it mentions | Nobody |
| Start enabled in every server | Allowed if requested | Never |

No extension can ping `@everyone`, `@here`, or a role.

#### How Olisar isolates and checks extensions

##### Sandbox isolation

Extension code runs in a separate process without your bot token, API keys, or access to files on your machine. It reaches outside the sandbox only through Olisar's host functions. Aside from logging, reading its own settings, and reading files uploaded to its slash commands, every host action requires a capability.

With `fetch`, an extension can reach public internet addresses only. Olisar blocks your own machine and private local networks, such as routers or home file servers, including redirects to them.

Every run has CPU, time, and memory limits so stuck code can't hang your bot. Each run starts fresh, and per-server storage (`kv`) is isolated to that single extension.

##### Signatures and source compilation

Olisar never runs prebuilt JavaScript from an `.olx` file or the marketplace. On install, it compiles the readable TypeScript source itself and runs it once in the sandbox to read the capabilities it asks for. A file can't hide requested capabilities.

Every Olisar install signs exports and published extensions with its own signing key, covering the `id`, `version`, capabilities, and source code. The install screen shows one of three signature states:

| Status | What it means |
| --- | --- |
| **Signed & verified** | The code matches what the key with the shown fingerprint signed |
| **Unsigned** | Anyone could have altered the file or stripped a signature; treat it as unverified |
| **Signature invalid** | The file changed after signing; Olisar blocks the install |

A valid signature proves the file matches what that key signed, not who controls the key. Use the fingerprint to recognize future files from the same signer. The author name shown on a file isn't signed and proves nothing. Once you install from the marketplace, Olisar accepts updates only if signed by the same key.

##### Marketplace checks and AI risk scores

The marketplace ties each publisher handle to one signing key and keeps every published version immutable. It doesn't manually audit code.

Publishers run an AI review on their own Olisar before uploading, which isn't a guarantee because it runs on their side. When you open the install screen, your own Olisar runs a fresh review using your Gemini model.

| Score | Reading |
| --- | --- |
| 0 to 30 | Low risk |
| 31 to 69 | Some concerns |
| 70 to 100 | High risk |

The risk score is a model's opinion, not proof of safety. It can miss subtle abuse, and it inspects only the first 24,000 characters of source code.

A verified publisher check mark means the publisher linked a Discord account that the marketplace can ban for abuse. It doesn't mean anyone audited the extension (see [The marketplace](#the-marketplace)).

#### Stop a misbehaving extension

1. Run `/killswitch` in Discord to turn the extension off in that server right away (see [Slash commands](#slash-commands)).
2. Open the Extensions tab and turn it off in every other server where it's enabled.
3. Open it with **Edit code** and delete it to remove its code and stored data.
4. If it came from the marketplace, report it with the flag button on its panel (see [The marketplace](#the-marketplace)).

## Reference

### Usage & rate limits

The Usage tab shows how much of today's free Gemini allowance Olisar has left, or how much it has spent this month with billing on. It also shows which model is replying right now and which features use the most requests. Any admin can open it.

Google's daily limits reset at midnight Pacific time, shown on the tab in your local time zone. All totals cover every server this bot is in, because they share one Gemini key. The **Fallback chain** shows the selected server's **Primary model** (set on Behavior) and every model below it (see [Models](#models)).

#### What the top numbers mean

On a free key, the top panel tells you whether Olisar can keep replying until the daily reset.

| Figure | What it means for you |
| --- | --- |
| **Left today** | Requests left across every model in the chain, and how long until the reset. |
| **Replying with** | The model answering right now, or **No model left** when today's allowance is gone. |
| Pace line | Whether today's rate will last until the reset, or roughly when you'll run out. |
| **Memory search** | Daily limit for searching memory and the knowledge base by meaning. |
| **Web search** | Remaining daily Google searches across all servers (a server can stop sooner at **Web searches per day**). Shows **not on this key** on newer free projects without Gemini 2.5 access. |

If **Memory search** runs out, Olisar still replies, but can't recall older messages, summaries, remembered facts, or knowledge-base passages until the reset. Message search falls back to matching words only.

Google doesn't publish free-tier daily limits, so Olisar starts with estimates and switches to Google's actual cap the first time Google turns a model away. A model Google turns away for the day counts as 0 left. A model Google doesn't serve to your project (such as Gemini 2.5 on newer projects) shows **Not on this key** and adds nothing to **Left today**.

##### With billing on

A key with billing on has no daily allowance to count down. Instead, the top panel shows **Spent this month** and a monthly projection, such as "of your $50 budget · on pace for $38". Without a budget, it reads "On pace for $38 by the end of the month".

The pace line warns at 80% of your budget and whenever the month is on pace to go over. **Free web searches** tracks usage against the 5,000 monthly searches Google includes, and **Memory search** shows today's count.

Dollar figures are Olisar's estimates from Google's standard paid rates, counted per calendar month in Pacific time. Thinking tokens count as output tokens, and memory search estimates tokens at about four characters per token. Check Google Cloud Billing for your actual bill.

The **Live** badge means the numbers are current. If the console loses contact with the bot, the badge changes to **Not responding**, the numbers dim, and a banner explains they are the last figures reported.

#### Make the allowance last

When the pace line warns you'll run out early, or you want to lower a monthly bill, cut back the busiest features:

1. Check **By feature** on Usage to see what spends the most requests.
2. Open Behavior and turn off **Speak up on its own** and **React with emoji** if they're on. Both inspect chat messages to decide whether to jump in.
3. Raise **Summary token threshold**, **Glossary mine threshold**, and **Persona rebuild (messages)** on Behavior so background tasks run less often.
4. Lower **Web searches per day** on Behavior. On a free key, each search also spends a request from Gemini 2.5 Flash or 2.5 Flash-Lite.
5. If **Image descriptions** is high, set busy image channels to **not indexed** on Channels. Every image posted in an indexed channel gets described. Setting a channel to **not indexed** also removes it from message search and deletes its indexed messages.

Summaries, impressions, the glossary, catch-ups, and image descriptions all run on the Flash-Lite models at the bottom of the chain. Those are the same models replies fall back to when top models run out. With billing on, these same steps reduce your monthly bill.

#### When every model is used up

When all models in the chain hit their daily limit, Olisar keeps reading and storing messages but can't send replies until midnight Pacific time.

- Anyone who addresses Olisar gets the **When rate-limited** reply ("i'm a bit rate-limited right now — give me a minute and try again?"), which you can reword on Command replies.
- The sidebar status reads **Rate-limited** (this also appears briefly if every model is resting on a per-minute limit).
- The sidebar shows **Out of requests** and an estimate of what today would cost with billing on. The pace line on Usage shows the same estimate ("With billing on, today would cost about $1.20."). Both include a **Turn on billing** link to Google AI Studio; the sidebar link is operator-only.
- Summaries, impressions, and glossary updates pause and catch up after the reset. Images posted in the meantime aren't described and stay searchable by file name only.

You have two ways to resume replies before the midnight reset:

- Turn on billing for the key's Google Cloud project. Olisar re-checks used-up models once an hour, and switches to billing on automatically once Google accepts a request (see [Models](#models)).
- Paste a Gemini key from a different Google Cloud project on API keys. Daily limits belong to the project, so a key from another project starts replying right away.

#### Fallback chain

The **Fallback chain** lists each model in the order Olisar tries them, with what's left today (or **Today** cost and requests with billing on).

| Status | Means |
| --- | --- |
| **Replying** | First model in the chain that can take a request right now. |
| **Standby** | Further down the chain, waiting its turn. |
| **Back in** `0:48` | Cooling down after a per-minute limit, a slow reply, or a brief Google error. Recovers on its own. |
| **Used up** | Out for the day, with the time it ran out. Skipped until the reset. |
| **Not on this key** | Google doesn't serve this model to your project (such as Gemini 2.5 on newer projects). Skipped until the next day. |

A hatched stretch on a used-up model's bar means Google reported the quota was gone even though this bot didn't use all of it. Limits belong to the Google Cloud project, so another app or bot sharing that project draws on the same allowance.

#### Model routing, By feature, and Stats

##### Model routing

This table appears once model routing handles a reply during the month. It shows each tier's replies for today and this month, plus what they cost (or would have cost on a free key). **Handed up** counts light replies finished by the standard tier, and **kept off Pro** counts deep replies sent to Flash because of Pro limits.

Under the table, a billed key shows how much less or more the month cost compared to replying with `gemini-3.8-flash` throughout. A free key shows how many replies went to Flash-Lite instead. See [Models](#models).

##### By feature

Shows where requests went today, over the last 7 days, or over the last 30 days. The five busiest features get their own rows, largest first, and the rest appear under **Other**. **Image descriptions** counts captions for uploaded images, and **Making images** counts Gemini-generated images. Cloudflare images and Memory search aren't counted here.

##### Stats

Four tiles show **Requests today** and **Tokens today** (compared to the same time yesterday), **Busiest minute** against that model's per-minute cap, and **Last ran out**. Underneath, **Requests per day** charts the last 14 days against a dashed daily limit line, with days you ran out in amber.

With billing on, **Spent today** (with yesterday's spend below it) replaces **Last ran out**, and the chart becomes **Spend per day** with no limit line.

#### Built-in pacing limits

Even with daily quota left, Olisar limits bursts so one member or channel can't drain the allowance at once.

| Limit | Default | When it's reached |
| --- | --- | --- |
| Replies to one member | 8 in a row, then 1 every 15 seconds | Olisar sends the **When rate-limited** reply once in chat and ignores further messages until a slot opens. `/ask` and `/catchup` show it privately each time. |
| Replies in one server | 30 in a row, then 1 every 4 seconds | Same as above. All DMs share one allowance. |
| Requests per model per minute | Set per model; see [Models](#models) | That model shows **Back in** and the next model replies. |
| Web searches per server | 100 a day (free), or 3,000 a month (billing on), set on Behavior | Olisar answers from what it already knows. Each server counts only its own searches. |
| Images per reply | 2 | Olisar posts what it made and says to ask again in another message for more. |

### Privacy & data

Olisar stores what it learns about your server in a database on the machine running the bot, and sends the text it works with to Google Gemini. Read this before turning Olisar on so you can tell members what it keeps, who receives it, and how to delete it.

#### At a glance

Olisar keeps messages from `memory` and `both` channels, a search index of every indexed channel (including `off` channels), DMs, member profiles, impressions, remembered facts, reminders, summaries, and glossary facts. Everything stays in a database on the operator's computer or server, with no Olisar cloud copy.

Google Gemini receives the text and images needed to write replies, summarize, describe images, and search memory. On Google's free tier, Google may use that data to improve its products and have human reviewers read it. Cloudflare receives only image prompts if configured, and the Olisar team receives only feedback, blank-reply reports you choose to send, and marketplace activity.

Any member can run `/forget-me` in Discord to erase their messages, facts, reminders, and search entries across every server and DM, or add `stop_remembering:true` to stop future recording. Admins can erase a whole server with **Clear memory** on Knowledge. Update backups keep older database copies until removed by hand.

#### Where data is stored

Each bot has its own database on the operator's computer or hosting server (see [Hosting & your data](#hosting--your-data) for folder locations). There is no Olisar cloud copy. Admins who sign in to the console read and change that database live, while only the operator has access to the file itself.

> [!WARNING]
> **Backups keep deleted data**
> Before each update, Olisar copies the database beside it as `olisar.db.pre-<version>` and keeps the last two copies. Moving a bot between your computer and a server leaves the old copy behind too. Deleting data with `/forget-me`, the member portal, or **Clear memory** doesn't reach those copies, so delete them by hand when a deletion must be complete.


#### What Olisar stores

| Data | What it holds | `/forget-me` |
| --- | --- | --- |
| Conversation memory | Messages from channels set to `memory` or `both`, and from DMs, with the author's display name, embed text, file names, and image descriptions | Deleted |
| Search index | Every message in every channel Olisar can read (including `off` channels) and DMs, unless set to **not indexed**. On from the start and reads back through history automatically (see [Memory & search](#memory--search)) | Deleted |
| Image descriptions | A short description of each image posted in an indexed channel, stored with the message. The image itself isn't kept | Deleted |
| Channel summaries | Rolling summaries of conversation memory, which can name members | Kept |
| Member profiles | Display name, avatar, roles, and join date for every member of every server Olisar is in, even if they've never talked to it | Kept |
| Impressions | A short characterization of a member, written by the model from their messages | Cleared |
| Remembered facts | Things Olisar chose to remember about a member | Deleted |
| Reminders | Reminders a member asked for, and ones Olisar set from a date they mentioned | Deleted |
| Glossary | The server's terms and lore, learned from conversation | Kept |
| Reference snapshots | Recent messages from channels set to `resource` or `feed` | Kept |
| Knowledge base | Pages, sites, and files admins added | Not member data |
| Blank-reply reports | The prompt and a snapshot of bot logs saved when a reply comes back blank while remote access is on | Deleted |
| Memory replays | The story of a server's history an admin makes on Knowledge, which can name and quote members | Member removed |
| Activity record | The last 50 statuses Olisar set itself and the last 50 prompts for images it generated | Kept |
| Activity log | Admin changes in the console or via chat, and member-portal actions with the member's IP address. Only the operator can read it | Kept |
| Sign-ins | Discord ID, username, and servers of each admin and member-portal user | Kept |
| Usage counts | Requests and tokens per model per day, and web searches per server per day, with no content | Not member data |
| Settings and keys | Configuration, Discord bot token, Gemini and Cloudflare keys, and Tailscale auth key | Not member data |

Server admins see members' profiles, impressions, and remembered facts on the Members tab. Members who opted out don't appear there.

When someone edits or deletes a message in Discord, Olisar updates or removes its copy in conversation memory, the search index, and reference snapshots. Summaries, facts, and glossary entries already drawn from that message stay.

A blank-reply report link works for 7 days. Expired reports are deleted the next time any reply comes back blank.

#### Direct messages

Olisar stores and indexes DMs unless a member turns that off with `/dm-indexing enabled:false`. A DM's messages and summaries are used only inside that same DM. They never come up in a server, in a server search, or for anyone else, admins included. The console shows how many DM messages exist, never their text.

Two details apply to DMs:

- Facts Olisar remembers during a DM are filed under the bot's main server (the one chosen during setup). They appear on that server's Members tab and member portal, and can come up when that member talks to Olisar there.
- The operator holds the database file on disk, which contains the DMs themselves.

#### What's sent to Google Gemini

Gemini writes every reply and handles Olisar's background work, so it receives the text and images needed for each task.

| When | What goes to Google |
| --- | --- |
| Olisar replies, or someone runs `/catchup` | The message and its images, recent messages in that channel or DM, recalled context (summaries, older messages, remembered facts, glossary, knowledge-base passages, reference snapshots), and tool lookup results including message searches |
| Background work | Conversation memory (to write summaries, impressions, and the glossary), plus conversation memory, summaries, remembered facts, and knowledge-base passages (to index them by meaning) |
| An image is posted | Each image posted in an indexed channel, so Gemini can write its description |
| An image is requested (billing on) | The prompt Olisar writes for Gemini to draw the image |
| Olisar's name is mentioned | A message mentioning Olisar's name without clearly addressing it, to check whether to reply |
| Optional features | Recent messages (when **Speak up on its own** or **React with emoji** is on), a member's live status or voice channel (when **Status & voice awareness** is on), and web search queries |
| An admin runs a tool | Messages from the search index when an admin presses **Create impression** on Members or **Deep mine from index** on Knowledge, and when an admin makes a memory replay there |

The rest of the search index stays on the machine. Text from an `off` channel goes to Google only when one of the lookups above returns it. Images posted in an indexed `off` channel are still sent to be described.

##### Free tier vs billing terms

On the free tier, Google's [Gemini API terms](https://ai.google.dev/gemini-api/terms) allow Google to use what Olisar sends, and what Gemini answers, to improve its products, and human reviewers may read it. Google states it disconnects that data from your account before review, and asks that nothing sensitive, confidential, or personal be sent on the free tier.

With billing on, Google doesn't use your data to improve its products and keeps logs only for a limited time to catch abuse. The setup wizard warns you when a key is on the free tier. If the operator is in the European Economic Area, Switzerland, or the United Kingdom, Google applies the paid terms to free requests too. See [Models](#models) for turning on billing.

#### What's sent to Cloudflare

If you enter Cloudflare keys on API keys, Cloudflare Workers AI receives the prompt for each image Cloudflare makes. Olisar writes that prompt from the member's request, so it can include words from what they asked for. Workers AI receives nothing else.

With billing on, Gemini makes images unless you turn that off, so Cloudflare gets a prompt only when Gemini can't make the image. Cloudflare's [data usage terms](https://developers.cloudflare.com/workers-ai/platform/data-usage/) state it doesn't train its Workers AI models on what you send.

#### Other services

| Service | What it receives |
| --- | --- |
| The Olisar team | Feedback and blank-reply reports you choose to send (optional bot logs include member and channel names), marketplace browsing, installs, and publishing, plus each signed-in admin's Discord ID for marketplace moderation |
| GitHub | Update checks |
| Tailscale | Console traffic while [remote access](#remote-access) is on |
| Extensions | Whatever their granted permissions allow; see [Security & trust](#security--trust) |

#### What Olisar doesn't collect

- It never joins a voice channel or records audio.
- A member's status, activity, or voice channel is read live only when someone asks (with **Status & voice awareness** on), and is never stored.
- Files members post aren't saved. Olisar stores only file names, plus text descriptions for images.
- Console sign-in requests only your Discord identity and server list, never your email address.
- Nothing typed in the test chat on the [Persona](#persona) tab is saved.
- Channels Olisar's role can't view aren't read at all.
- No analytics or tracking is sent anywhere.

#### Member controls

Members run these slash commands in any server Olisar is in. Slash commands don't work in a DM with Olisar, where a member can ask Olisar in conversation to stop saving their DMs instead.

| Control | What it does | What it covers |
| --- | --- | --- |
| `/privacy` | Shows a private summary of what Olisar keeps, with a link to the member portal if open. Works regardless of [access rules](#access-control) | Changes nothing |
| `/forget-me` | Deletes the member's messages, search-index entries, remembered facts, reminders, and blank-reply reports, removes them from memory replays, and clears their impression | Every server Olisar is in now, and DMs |
| `/forget-me stop_remembering:true` | Same as above, then stops storing or indexing anything they write going forward (Olisar still replies to them) | Every server (including ones Olisar joins later) and DMs |
| `/dm-indexing enabled:false` | Stops saving and indexing their DMs. Already-saved DMs stay until `/forget-me` | DMs |
| [Member portal](#member-portal) | View and download stored data, delete individual facts, cancel reminders, pause recording for 24 hours or 7 days, turn recording or search off, or erase data | The server it's opened from (DM saving covers all servers) |

##### What deletion doesn't reach

- `/forget-me` keeps the member's basic profile (name, avatar, roles, join date), Olisar's own replies to them, and any summaries, glossary entries, or reference snapshots that mention them.
- The member portal's **Erase** covers only the server it's opened from, so DMs and other servers stay.
- Neither `/forget-me` nor the portal deletes database backups (`olisar.db.pre-<version>` or old copies left after moving a bot).
- After `stop_remembering:true`, a member can be remembered again in a server only by switching **Remember me here** back on in the member portal. Without the portal open, the opt-out has no off switch.

#### Admin controls

- On Channels, each channel's mode controls whether Olisar keeps conversation memory there, and **not indexed** keeps it out of the search index and erases what's already indexed. See [Channels](#channels).
- **Clear memory**, at the bottom of Knowledge, permanently erases everything Olisar learned about one server. It removes conversation memory, summaries, the search index, remembered facts, the glossary, member profiles and impressions, the knowledge base, and memory replays, while keeping settings, opt-outs, and DMs. There's no undo.
- When Olisar leaves a server, that server's data stays in the database, and neither `/forget-me` nor the console can reach it anymore. Run **Clear memory** before removing Olisar if you want that server's data deleted.

### Troubleshooting

Find the problem you're seeing below and work through the checks in order. If nothing matches, the operator can check recent logs under **Settings > Logs** and send them to the Olisar team from **Settings > Feedback** (see [Console settings](#console-settings)).

#### Replies and chat

##### Olisar doesn't reply in a channel

1. Check the channel's mode. Every channel starts as `off`, and Olisar only replies in channels set to `respond` or `both`. Open Channels, update the channel (or its parent channel, for threads and forum posts), and press **Save changes**, or run `/olisar watch` in Discord. See [Channels](#channels).
2. Check Discord channel permissions. If Olisar answers elsewhere but never in one channel, give its Discord role **View Channel** and **Send Messages** there.
3. Check how you addressed it. If Olisar answers "olisar, is it down?" but ignores "olisar was down again", **Only when addressed** is on. @mention it, reply to its message, or talk directly to it, or turn **Only when addressed** off on Behavior.
4. Check role access rules. If Olisar answers some members and silently ignores others, open Access. Marking any role as allowed shuts out everyone without it, and a blocked role shuts that member out even with an allowed role. See [Access control](#access-control).
5. Confirm the message wasn't from another bot. Olisar never replies to bots.

##### Olisar doesn't reply anywhere in a new server

1. Check whether the server is waiting for approval. New servers wait unless they are the main server, the first server Olisar joined, or a server the operator owns. Until approved, Olisar stays quiet and slash commands answer "This server is waiting for the bot's operator to approve it."
2. If it's waiting, the operator sees "Olisar was added to" the server's name at the top of the console and presses **Approve**. See [Servers](#servers).
3. Check the **Get started** list under the server switcher. If it shows **Choose reply channels**, no channel is set to reply yet.

##### Olisar doesn't reply to DMs

1. Open Behavior for your main server and turn on **Reply in DMs**. DMs follow the main server's Behavior and Access settings.
2. Check for rate limiting. All DMs share one reply allowance, so a busy DM inbox hits the limit sooner (see [Usage & rate limits](#usage--rate-limits)).

##### Slash commands are missing

1. Make sure you're in a server channel, not a DM. Olisar registers slash commands only in servers.
2. If the server is new, have the operator approve it first; commands appear once it's approved.
3. If `/olisar` or `/killswitch` is missing, confirm you have **Manage Server** in Discord. See [Slash commands](#slash-commands).

##### Olisar says it's rate-limited

When Olisar replies "i'm a bit rate-limited right now — give me a minute and try again?", open Usage to find which limit you hit:

1. If **Left today** is 0 and **Replying with** reads **No model left**, every model is used up for the day. The sidebar reads **Rate-limited** until limits reset at midnight Pacific time.
2. With billing on, if the sidebar reads **Budget spent** and **At the budget** is **Stop until next month**, Olisar stops until the next month. Raise the budget on API keys to start again sooner (see [API keys](#api-keys)).
3. If quota is still left, one member or the whole server sent messages faster than Olisar's burst limits. Wait a few seconds and try again.

See [Usage & rate limits](#usage--rate-limits) for ways to make your daily allowance last.

##### Olisar says its mind went blank

The reply "…my mind just went blank there. mind rephrasing?" means Gemini failed for a reason other than rate limits, or returned nothing usable.

1. If it happens on every message, have the operator check API keys. A missing Gemini key shows **Not set**, and a key Google refuses shows an error under the field. See [API keys](#api-keys).
2. If it happens once, ask again or rephrase. With [remote access](#remote-access) on, the blank reply includes a **Report this** button for the person who got it. It opens Feedback with the prompt and bot logs attached (admins open the console; members open the [member portal](#member-portal), if enabled). The link expires after 7 days.

#### Features

##### Web search stopped working

When web search isn't available, Olisar answers from what it already knows. Check these in order:

1. Turn on **Web search** under Behavior if it's off.
2. Check that this server hasn't reached its **Web searches per day** cap (or **Web searches per month** with billing on). That cap counts this server's searches only.
3. On a free key, check **Web search** on Usage. If it shows 0 left, Google's shared allowance is spent until midnight Pacific time, and raising the server cap won't help.
4. With billing on, check if your monthly budget is spent. Web search stops once the budget is spent, whatever **At the budget** is set to.

##### Olisar says it can't make images

Because members get the same refusal for every image error, check API keys in order:

1. With billing on, confirm **Make images with Gemini** is on and the monthly budget isn't spent.
2. On a free key (or for Cloudflare fallback), check that a Cloudflare API token and account ID are entered. Look under them for "Cloudflare didn't accept that token." or "That token can't use this account."
3. If the token checks out, you've likely used Cloudflare's free daily allowance, and images return when Cloudflare resets it. See [Images](#images).

##### Olisar doesn't use a knowledge source I added

Find the source under **Sources** on Knowledge:

1. If it shows **Queued**, **Reading**, or **Indexing**, wait for it to finish.
2. If it shows **Error**, check the error message under its name in the table below, fix the cause, and press **Retry**.
3. If there's no badge and Olisar still misses it, check **Memory search** on Usage. New passages wait to become searchable while the daily memory-search allowance is spent. See [Knowledge base & glossary](#knowledge-base--glossary).

| Error under the source | Cause and fix |
| --- | --- |
| `no content could be extracted` | The page needs JavaScript, isn't HTML, or `robots.txt` blocks Olisar. Upload the content with `/olisar learn-doc` (PDF, DOCX, TXT, or MD, up to 10 MB) instead. |
| `couldn't read it this time` | A re-read failed. Olisar keeps the passages from its last good read; press **Retry** once the site works again. |
| `not read: <host> points at a private or local address` | Olisar only reads public web addresses. |

##### Olisar can't find a message I know was posted

Check these in order:

1. Confirm the person asking can open that channel in Discord. Search returns only channels the asker can view.
2. Check Channels to make sure the channel isn't set to **not indexed**. If it is, set it to **indexed** and press **Save changes**.
3. If the message was posted while Olisar was offline, or before Olisar could read that channel, press **Re-index all** on Knowledge or run `/olisar reindex`.
4. Check the **Message search index** card on Knowledge to see if Olisar is still reading that channel's history.
5. If none of those apply, the author may have opted out or turned off search. See [Memory & search](#memory--search).

##### Olisar won't change its settings when asked

1. Confirm you have **Manage Server** (or are the operator). Nobody else can have Olisar change settings in chat.
2. Check **Require the PIN** on Access. It's on by default, and without a PIN set the card says "No PIN is set, so Olisar refuses these until one is."
3. Have the operator set a PIN under **Settings > Security**, or turn the requirement off on Access. See [Access control](#access-control).

##### An extension command says the extension is off

The extension is turned off in this server, either on Extensions or by `/killswitch`. Turn it back on from Extensions. See [Extensions](#extensions).

##### Olisar says every member is offline

**Status & voice awareness** shows who's in voice right away, but reading online status needs Discord's **Presence Intent**:

1. Turn on **Presence Intent** under **Bot > Privileged Gateway Intents** in the [Discord Developer Portal](https://discord.com/developers/applications).
2. Start Olisar with `OLISAR_ENABLE_PRESENCE_INTENT=1`. Without both, every member reads as offline. See Behavior.

#### Bot status and hosting

##### The bot status says Can't connect

Discord refused the bot. Only the operator can reconnect it. Open the drawer at the bottom of the sidebar and check the hint under **Can't connect**:

1. If it reads **intents off, tap to fix**, your **Message Content Intent** or **Server Members Intent** is off. Tap the power button beside it so Olisar turns them on and reconnects. For an app in 100 or more servers, Discord blocks that fix: turn both on under **Bot > Privileged Gateway Intents** in the [Developer Portal](https://discord.com/developers/applications), then tap again.
2. If it reads **tap to try again**, tap the power button to reconnect. If the console then says "Discord rejected the bot token", the token was reset in Discord. Reset the bot's configuration under **Settings > Bots** and set it up with the new token. Settings and memory stay, though credentials and API keys must be entered again. See [Create your Discord application](#create-your-discord-application).

If the drawer reads **Can't reach Discord** instead, Discord is down or the computer running Olisar has no internet connection. The bot keeps trying and comes online by itself once it gets through. To try right away, the operator taps the power button.

##### The bot shows as offline

1. Open the drawer at the bottom of the sidebar. If it shows **Bot offline** with **tap to power on**, the operator taps the power button to start it.
2. If the console won't load, or the drawer reads **Bot status unknown**, the computer running Olisar is asleep or off, or Olisar was quit from the menu bar or system tray. Closing the window doesn't stop the bot. Wake the machine or reopen Olisar. See [Hosting & your data](#hosting--your-data).

##### A bot couldn't start

After three failed starts in a row, the console says the bot couldn't start and shows the end of its output while your other bots keep running. Press **Try again**. If it fails the same way, read the output for the cause or send it to the Olisar team from **Settings > Feedback**. See [Running multiple bots](#running-multiple-bots).

##### The server panel says Unreachable, or deploying failed

If the server panel reads **Unreachable**, the desktop app can't reach your server over SSH (the remote connection it uses to manage servers):

1. Check that the server is on and, for a local network (LAN) address, that your computer is on the same network. Your bot can stay online in Discord even while the panel is unreachable.
2. On macOS, allow Olisar under **System Settings > Privacy & Security > Local Network**.
3. If the server's address or sign-in details changed, open the panel's **More** menu and choose **Reconnect**.

For other server panel statuses, see [Host on a server](#host-on-a-server). For SSH connection errors or failed deploys, see [Set up your own server](#set-up-your-own-server) or [Set up a cloud server](#set-up-a-cloud-server).

#### Signing in and remote access

##### Sign-in fails

Check the error you see:

1. If Discord says the redirect URI is invalid, add your console's `…/auth/callback` URL under **OAuth2 > Redirects** in the Developer Portal and press **Save Changes**. For a web link, copy the exact URL from **Settings > Remote access** (see [Remote access](#remote-access)). If the desktop app's usual port was busy, its local address changed and must be registered again (see [First-run setup wizard](#first-run-setup-wizard)).
2. If you see `invalid or expired state`, sign-in took longer than 10 minutes, finished in another browser, or cookies were blocked. Start again from **Continue with Discord** in the same browser.
3. If you see `token exchange failed`, Discord rejected the client secret, usually because it was reset after setup. Reset the bot's configuration under **Settings > Bots** and set it up again (see [Running multiple bots](#running-multiple-bots)).

##### The console says Access denied

Your Discord account doesn't have **Manage Server** on any approved server Olisar is in (servers waiting for approval don't count). Ask for **Manage Server** or sign in with an account that has it. Members without **Manage Server** see the [member portal](#member-portal) instead if a server has opened it.

##### I was signed out without warning

Olisar checks **Manage Server** on every request, so losing it on every server signs you out right away. Admins other than the operator are also signed out when the bot is offline for more than 5 minutes, and every session ends after 14 days. Sign in again.

##### A server is missing from the server switcher

1. Press **Log out** and sign in again. Olisar reads your server list when you sign in, so newly added servers or new **Manage Server** permissions appear after signing back in.
2. If the server is new, make sure the operator approved it. Unapproved servers don't appear in the switcher. See [Servers](#servers).

##### Other admins can't open the web link

Open the drawer at the bottom of the sidebar and check the web access status:

1. If it reads **Web access off**, the operator turns it on under **Settings > Remote access**.
2. If it reads **Reconnecting…**, wake the operator's computer. If it stays stuck, the operator turns remote access off and on again under **Settings > Remote access**.
3. If an old link stopped working after the address was renamed, share the new link and register its `…/auth/callback` URL in the Developer Portal.
4. If the admin sees **Access denied**, follow the **Access denied** section above. See [Remote access](#remote-access).

##### Remote access won't turn on

1. If you see "couldn't join your tailnet" (or "Tailscale rejected the auth key" on a server panel), Tailscale refused the auth key because it's mistyped, expired, revoked, or already used. Create a reusable key in Tailscale and try again.
2. If Tailscale shows an error with a link in it, Funnel isn't enabled for your Tailscale network (tailnet). Follow that link, turn Funnel on, and enable remote access again. See [Remote access](#remote-access).

#### Installing

##### Windows says it protected your PC

The Windows installer isn't code-signed, so SmartScreen warns about an unknown publisher. Choose **More info**, then **Run anyway**. See [Install the desktop app](#install-the-desktop-app).

