## [Unreleased]

Some replies Olisar meant as two messages went out as one, with an emoji pressed against the next word: "forgot you were the expert on yellow dustballs 💀could swear nyx had that same ugly tint lately". Nothing was dropping a break. Gemini reads the parts of a turn run together, so each reply Olisar had sent in pieces came back to it in the history as one glued line, and it wrote new replies the same way. Members' lines in the history were glued the same way, speaker into speaker.

Olisar ran in two places: the computer with the desktop app on it, which has to stay on, or a cloud VM. A home server, a spare Mac or an old PC was left out, though it's already on all day and costs nothing extra. The server setup assumed what a cloud provider hands out: a public IP, port 22, a login that needs no password for `sudo`, and Ubuntu. Machines people own have a `.local` name or a LAN address, a password on `sudo`, another distribution, Docker switched off, or no Linux at all. Setup now signs in with a password or a key, looks at the machine before it changes anything, and says what deploying will do to it.

Linux servers keep using Docker. On a Mac or a Windows PC, Docker means a virtual machine that only starts once someone signs in, so there the bot runs from the same build the desktop app uses, started by the system. That way it comes back after a power cut with nobody at the keyboard, except on a Mac with FileVault on, which waits for someone to unlock it.

Trying this on a slow machine showed that a server got three minutes to start a new release before the update was called a failure and undone. A first start there takes longer than that.

Starting and reconnecting did far more than they had to. Each start put every server's slash commands up twice, and Discord takes two such changes a minute, so startup then sat out the rest of that minute half finished, and a reconnect or an extension change in that time waited too. Every member was downloaded again just after the connection had delivered them, and saved one at a time: with ten servers of 1,000 members, catching up after a reconnect took 85 seconds. The bot also waited a fixed 2 seconds after its last server arrived and 5 seconds before every new session. On a small test server a start now finishes in 3 seconds instead of 65, and a reconnect in 2 instead of 9.

Everything Olisar does unasked ran on a fixed clock: a look for a conversation to join every 25 seconds, for something to react to every 30, for a due reminder every 30. So a message waited 11 to 17 seconds on average after it was old enough to act on, and a reminder went out up to half a minute late.

Some replies took two minutes to start. Olisar embeds each message to look up related memories before it asks the chat model anything, and that request waited in the same queue as background indexing, and for two minutes after Google had refused one. A Gemini model that never answered held a reply for a minute, large photos went to Gemini as posted, and searches the model asked for together ran one after another. An ordinary reply takes about as long as it did, because nearly all of that is the model writing and the typing time.

Looking things up in memory took longer with every message stored, because finding old messages by meaning compared the question with every one of them, before each reply. Knowledge-base crawls fetched one page at a time and shared a worker with indexing, so each blocked the other, and saving a source that had changed throughout held the database for 10 seconds, longer than the 5 that other writers wait. Because crawls now follow links in page order, the first re-read after updating can change which pages a site over its page limit covers, once.

Extensions stalled whenever a few members left a modal or a button prompt open: a slash command waiting for an answer holds a sandbox worker for up to 15 minutes, and every extension shared the same four.

Opening the console over remote access was slow. Each connection through Tailscale's relay takes about half a second to open, a browser opened several of them, and the console downloaded code for screens nobody had opened before it asked for the first page's data. Over the public address, median load time dropped from 3.2 to 1.6 seconds on a first open, and from 1.2 to 0.5 on a reopen. The console and the bot also share one process and one SQLite file, so a page that read every message to count them held up the bot, and clearing a search index kept it from saving messages until it finished. On a test server with 400,000 indexed messages, 34 of the console's requests took 2.5 seconds one after another and now take 0.8.

Launching waited too. The desktop app showed nothing for about four seconds while the backend loaded every library a bot might need, and the bot and console both waited for Tailscale, up to 97 seconds when it was unreachable. Updating downloaded the whole app or server image each time. Because the installed version runs the update, the first update onto this one still downloads everything.

The docs were accurate but hard to follow. Setup had no short path from download to a first reply. One hosting page of about 4,800 words mixed cloud servers with Linux, Mac and Windows machines, so readers had to pick out the parts for their case. Troubleshooting put causes in wide tables without saying what to check first.

When a bot moved to another host, its Tailscale device stayed behind. The new host joined Tailscale as a second device and got a name like `olisar-1`, because the old one still had `olisar`, so the console's old address stopped working. Bots that already moved with an earlier version keep the address they have now.

A review of everything since v2.1 found that most of what was still broken broke when something else did. A bot that started before its network was up stayed offline. A request Google never answered stopped indexing and unprompted replies until a restart, and a reminder that came due while Discord was unreachable was lost. Being cut off partway through a server update, a move or an upgrade left the wrong thing running. The rest was mostly text ending up where it shouldn't: a private channel's detail in everyone's glossary, messages kept out of search turning up in it, and long replies arriving out of order.

### New

[77cf58e] — A bot can run on a Linux machine you own, reached by a LAN address, a `.local` name, a domain or a Tailscale address, on any SSH port.

[d127215] — A bot can run on a Mac or a Windows PC you own, with no Docker. It starts with the computer (on a Mac with FileVault on, once someone unlocks it), restarts if it quits, and keeps the computer awake while it's on.

[77cf58e] — Olisar can sign in to a server with the account's password, which it uses once to add its SSH key and set the server up, and doesn't save.

[77cf58e] — Check connection says whether a deploy would work on a server and what it would install or change there. When something on a Linux server or a Mac needs an administrator, it shows the command to run; on Windows, it asks for an administrator's account.

[01d97b7] — Your own server is a choice in the setup wizard and in Move / change hosting, and connecting to a server that already runs Olisar works with one you own.

[5f6d870] — The deploy step explains how to turn on SSH on a Mac or a Windows PC, and gives the command that adds Olisar's key to either.

[2ada31e] — Each release carries builds for Mac and Windows servers.

### Changed

[77cf58e] — Setting up a Linux server installs Docker Compose when only that is missing and starts Docker when it's off, where before both stopped the deploy.

[77cf58e] — After an update, a Linux server clears out only Olisar's own untagged Docker images, not every untagged image on the machine.

[b327bce] — A release gets up to seven minutes to start on a server before it counts as failed, instead of three. One that keeps crashing is still caught early.

[238befb] — The docs cover hosting on a machine you own: what it needs, what Olisar changes on it, and how to remove it.

[99d7283] — A server's slash commands are sent to Discord only when they've changed, once, after checking what Discord already has.

[24c98a4] — The member list is saved in batches from what the connection already delivered, and downloaded only when that came up short.

[07606a3] — Channels and roles are saved only when something about them changed, instead of every 90 seconds, and every server's are saved before any channel's messages are read.

[23caaaf] — Olisar is ready as soon as its last server arrives, and waits before a new session only when the last one began under 5 seconds ago.

[23caaaf] — Olisar connects showing its last status until it has thought of a new one.

[e6ad07a] — Olisar decides whether to join a conversation once a message has gone 15 seconds unanswered, and whether to react once it's 5 seconds old, instead of at the next 25 or 30 second check. Each server still gets at most one join check every 25 seconds and one reaction check every 30.

[e6ad07a] — A reminder is delivered at the time it was set for, not up to 30 seconds after.

[e6ad07a] — Looking for something to join or react to takes one or two database queries however many servers and channels there are, where two servers of 12 channels took 32.

[ae6caa3] — A reply waits at most 2 seconds for the embedding model to be free and 5 for it to answer, then goes ahead with the glossary, the member's impression and roles, and the resource and feed channels, but no related messages, summaries, facts or knowledge-base passages.

[ae6caa3] — Indexing leaves 10 of each minute's embedding requests for replies.

[ec863c9] — Searches and memory lookups the model asks for together run at the same time.

[bc5074f] — A message's images are downloaded at the same time, alongside its embedding and the message it replies to.

[9bdb71b] — Time the typing indicator was already up while a slow reply was being written counts toward the first message's typing time.

[d68e4b5] — After Google turns the embedding model away, Olisar skips it for as long as Google asks, between 5 seconds and 2 minutes, instead of always 2 minutes.

[d68e4b5] — A memory search for text Olisar embedded recently works even while the embedding model is out.

[f6a9774] — If a model hasn't responded to a reply in 15 seconds (30 for Gemini Pro), Olisar asks the next model too and uses the first answer.

[f6a9774] — A model that loses that way, or hasn't answered after a minute, is skipped for 2 minutes instead of 15 seconds.

[f6a9774] — The check on whether a message is addressed to Olisar gives each model at most 5 seconds.

[8af4b81] — The connection to Google stays open for 3 minutes while idle between requests instead of closing after 15 seconds.

[1dc1c6b] — Images over 1 MB are shrunk before they're sent to Gemini, to 2,048 pixels on the longest side for most photos.

[6d13ea5] — On servers with more than about 8,000 remembered messages, finding old messages by meaning narrows them down with a short code per message first, cutting a search of 350,000 messages from 228 ms to 38 ms and what Olisar looks up before each reply from 270 ms to 46 ms.

[2325de3] — On a server with 400,000 messages, Olisar's part of making a memory replay, leaving out the wait for Gemini, takes 4 seconds instead of 18 and no longer pauses the rest of the bot for up to a second and a half at a time.

[40cdf94] — Summaries and member impressions find their messages without reading a channel's or member's whole history, which takes an impression's lookup from 70 ms to 2 ms.

[77e906d] — Indexing a server's history reads up to 6,000 messages a minute instead of 600.

[77e906d] — Direct messages from before the search index existed are added to it 2,000 at a time instead of 150.

[77e906d] — Images in old posts are described after the posts are indexed, at the same rate as before.

[fbec6d4] — A bulk delete removes all its messages' vectors together, and an edit event that doesn't change the message isn't written.

[ef37123] — With billing on, a backlog of messages waiting to be indexed by meaning is worked through up to nine times faster, keeping half of each minute's limit for replies.

[6d13ea5] — The first start after updating builds those codes and the new indexes once, which takes about 13 seconds for 400,000 messages.

[781c9f0] — Knowledge-base indexing runs beside source reading, starts within a couple of seconds, and uses up to half of the Gemini key's per-minute embedding limit.

[781c9f0] — Asking the same thing again shortly after reuses the earlier embedding instead of requesting it again.

[d6a3859] — Crawls fetch up to four pages at once, a tenth of a second apart, and parse each page once.

[d6a3859] — Crawls honor a site's `Crawl-delay` up to 10 seconds and fetch one page at a time when one is set.

[d6a3859] — Re-reads send back a page's `ETag` so unchanged pages aren't downloaded again, and skip parsing unchanged HTML when there's no `ETag`.

[4e33a1a] — Crawls stop starting new pages after an hour.

[1193107] — Word documents are extracted faster by reading each paragraph once instead of twice (338 ms of CPU instead of 609 ms for 3,000 paragraphs).

[dd07a65] — Listing sources on the Knowledge page and deleting a source take one query per kind instead of one per source or per passage.

[d6a3859] — Saving a re-read source writes passage changes in batches instead of one passage at a time.

[6f576c3] — Installing or saving an extension no longer compiles the same source twice.

[5dd0936] — A small extension tool runs in 0.25 ms instead of 1 ms, because its sandbox is prepared ahead of time.

[5dd0936] — A sandbox process starts in half the time, 60 ms instead of 120 ms.

[ce2b7f1] — `host.fetch` no longer repeats 13 ms of TLS setup for every request, and a run that fetches from the same host several times reuses its connection.

[04cfcbc] — Refreshing the list of extensions rebuilds only the ones that changed, which takes about half as long with 24 extensions.

[04cfcbc] — Olisar finds the extensions that handle an event without reading the code of the others.

[6f576c3] — The TypeScript compiler that builds extensions loads in about half the time (508 ms to 260 ms), because Olisar loads only the part that converts code.

[0d57084] — Olisar fetches the HTTPS certificate as soon as a remote access address is up, cutting the first visit to a new one from 37.6 seconds to 0.7.

[0d57084] — The remote access address offers HTTP/2, so a browser loads the console over one connection instead of five or six.

[4b83bec] — The first visit after remote access restarts, as it does for an update or a rename, usually takes a second or two instead of 16 or more.

[2d8bfc1] — The bot and the desktop console no longer wait for Tailscale at launch, coming up in about 7 seconds instead of 97 when Tailscale is unreachable (on a server VM, the bot starts right away while the console still waits, since the address is the only way to reach it).

[79c5e05] — The console requests its first page's data while its script is still downloading, instead of waiting until after.

[130fb62] — The script the console loads first is 158 KB compressed instead of 313 KB. Docs, setup, Usage, Developer, the member portal, the server panel and the memory replay are files of their own, most of them fetched once the console is on screen.

[0c5a1f7] — A database query takes one trip to SQLite's thread instead of four, and one that only reads no longer ends with a commit and a rollback. This applies to the bot as well as the console.

[7988561] — Message counts come from new indexes. The Knowledge page's channel list takes 52 ms instead of 227 ms, a member's own overview in the member portal 28 ms instead of 101 ms, and opening the memory replay 165 ms instead of 524 ms.

[fdecb2b] — The sign-in check on every console request is one query.

[6693e5f] — The Members page's data takes 165 ms instead of 546 ms, and usage totals 6 ms instead of 42 ms.

[402293c] — The console asks the marketplace about six installed extensions at a time. With ten installed, the check takes 147 ms instead of 754 ms.

[f03a43e] — Clearing a search index or re-indexing deletes in batches, and the bot saves messages in between. Clearing 340,000 messages takes 10 s instead of 4 s, and the longest a save waited in testing was 0.6 s instead of 3.8 s.

[1326080] — The desktop app opens its window as soon as it launches, and shows the console in it once the backend is ready.

[1326080] — If the backend can't start, the app says so in one dialog and closes.

[07909fa] — In the desktop app, the first bot starts while the rest of the backend is still loading, and on quit the bots sign out while the console shuts down instead of after it.

[07909fa] — A bot that crashes after running for at least five minutes restarts right away. One that crashes sooner still waits, a little longer each time.

[07909fa] — Quitting no longer waits for a request that's held for a bot that hasn't finished starting.

[9d9bc1b] — Discord, Gemini and SSH libraries load when something first needs them, so the console answers before they do.

[2693e08] — Starting a bot whose database and built-in extensions are already up to date skips the work of checking them in full.

[19d8147] — A Mac update downloads only the parts that changed (about 11 MB between v2.1 and v2.2.beta-1), builds the new version from the installed one, checks every file and the signature, and uses the whole `.dmg` if that fails.

[19d8147] — Whole downloads on Mac and Windows use eight connections and resume any interrupted part.

[19d8147] — The Mac app reopens once the new version is in place, before the old one is deleted.

[465a2b4] — The Python packages, Tailscale helper, and code editor stay in unchanged layers of the server image, so a server pulls about 5 MB when they haven't changed.

[465a2b4] — The server image includes compiled Python, shortening startup on a small server.

[c5e1999] — A server update ends about 5 seconds after the new version first responds, instead of waiting for Docker's next health check.

[d3c4cfd] — Checking and updating a server takes fewer SSH commands.

[d524a92] — On a Mac, the backup taken before a new version changes the database is an instant clone instead of a full copy.

[bee0998] — The ban list syncs over a single connection that stays open.

[8874d7d] — The backend fetches the release list from GitHub only when it has changed.

[a6c7d4a] — The backend checks its TypeScript compiler after it's running, so it starts sooner.

[77e705f] — Every user docs page, the README and the server deploy README are rewritten to lead with the common task, and most are shorter.

[77e705f] — A new Quick start page covers setup from download to a first reply.

[77e705f] — Host on a server is now a short overview, with Set up a cloud server and Set up your own server as separate pages.

[77e705f] — Troubleshooting lists numbered checks for each problem, starting with the most likely cause.

[77e705f] — Privacy & data now covers memory replays: what they store, that making one sends indexed messages to Google Gemini, and that `/forget-me` takes a member out of them.

[f1d7c46] — Moving a bot takes its Tailscale device along with its data, so its console address and Discord redirect URL stay the same. After a move to this computer, the address works again once remote access is turned on.

[f1d7c46] — After a bot moves off this computer, the desktop app stops publishing its console from here.

[48a7b0a] — On every pull request, a new CI workflow runs the Python tests, desktop updater tests, Funnel helper's Go tests, and console build, which includes the design linter and type check.

### Fixed

[90497c1] — A model that never answers can't hold up the bot's startup status; after 30 seconds the next model is asked.

[23caaaf] — Olisar's status no longer disappears when Discord makes it start a new session.

[99d7283] — Uninstalling an extension takes its slash commands down right away, not at the next restart.

[99d7283] — A server Olisar was added to while it was reconnecting is recorded, and waits for approval, without a restart, and one still waiting no longer gets slash commands when Olisar starts.

[07606a3] — A Discord outage in a server no longer erases its channel list, along with which channels were left out of search.

[9e328c5] — Olisar's earlier replies reach the model with a break between their messages, and members' lines with a line break between them.

[5bab206] — A reply with a reaction face like 💀 run straight into the next word is sent as two messages, split after the face.

[7aa31c8] — A welcome message no longer prints a new member's username inside mention brackets, as in "welcome to rni <@xachilles1x>". Text an extension gets from the model shows a mention the model made up from a name as the plain name.

[d127215] — Moving a bot from a server on an older release to this computer no longer fails with a database error.

[0757ddd] — Losing the connection partway through a move no longer leaves a second copy of the bot starting on the new server. When Olisar can't stop that copy, it says where to.

[1e43252] — A Linux server whose bot crashes at every start gets the update that fixes it started. Before, Olisar took the server for stopped and only saved the update for its next start.

[0a2bb44] — An update of a Linux server that was cut off before the new release started is finished the next time, instead of being reported as already done.

[1aad967] — A failed update of a Linux server goes back to the release that was running, even when an earlier update was cut off.

[0757ddd] — A move that fails shows its log.

[9a3e5ed] — A reply held up by a slow model no longer stops Olisar joining conversations or reacting in its other servers until it's done.

[5eb62f6] — Asked to search the knowledge base or its memory while embeddings are rate limited, Olisar says it couldn't check.

[8db7260] — Many replies searching at once no longer wait up to 30 seconds for a database connection, or fail for want of one.

[ec863c9] — Two web searches finishing at the same moment both count toward the server's search cap.

[a122129] — Olisar no longer waits 5 seconds and then forgets that a model is used up for the day when Google says so while a reply is saving its data.

[77e906d] — Clearing the index, re-indexing, or turning a channel's indexing off while its history is being read is no longer undone by the page in progress.

[ef37123] — Deleting a message while its batch is being indexed by meaning no longer makes the whole batch fail and get paid for again.

[f3e3071] — A message posted just as another is deleted no longer ends up filed under the deleted one's meaning.

[6f89c85] — Messages stored before keyword search existed are added to it at startup.

[d6a3859] — Crawls follow links in the order the page has them instead of an order that changed on each restart.

[d6a3859] — When a site returns 429 or 503, a crawl waits, retries the page, and fetches one page at a time from then on instead of dropping it.

[18fa074] — A tool call no longer waits for members to close their modals, since slash commands run on eight workers separate from tools, buttons and events.

[2d8bfc1] — Turning remote access off while it's still connecting now works.

[75acfb9] — Settings → Remote access says "Starting…" instead of "Off" while it's connecting at launch.

[7eecbd1] — A message posted during a clear is kept.

[9632319] — The animation shown during desktop app and server updates no longer forms a bright white clump at the top on displays faster than 60 Hz or with reduced motion on.

[b7cc668] — Links to the setup guides in the console's Docs tab now open on the docs site instead of doing nothing.

[fd709c5] — On the docs site, subheadings in the setup guides no longer appear at the same size as main headings, and a warning no longer shows as raw text.

[20eba02] — Clear memory deletes the server's memory replays, which can name and quote members. One being made at the time stops and saves nothing.

[69e8c5d] — The dialog for turning off the PIN on settings changes says that members with Manage Server and the operator could then make them, not anyone who can use Olisar.

[1455313] — The Report this extension button on an installed extension shows only for the operator, the one person whose report the API accepts.

[e326819] — The note on editing a built-in extension says that your edits stay until a release ships a newer version of it.

[4700688] — A one-character publisher handle is refused with the length it needs before anything is sent to the marketplace.

[44c13d9] — The setup wizard and the server install script say "console" where they said "dashboard".

[e1b7ee3] — The line `/privacy` adds about the member portal has a label on the Command replies page instead of `privacy_portal`.

[933cdb4] — Olisar no longer treats every channel and member as already on cooldown for joining conversations and reacting when it starts soon after the machine boots.

[a3238cb] — Opening the extension editor in a console left open during an update offers a reload, instead of saying "Loading editor…" for good.

[93f2a6f] — A message with square brackets around a link, such as a Markdown link titled with a bare domain, no longer goes unanswered.

[baf3105] — A request Google never answers no longer stops unprompted replies, image descriptions, or memory and knowledge indexing until a restart.

[cb20a3b] — A wrong API key or an image Google can't read no longer changes how much a model thinks until the next restart.

[4d76b70] — A model that's rate limited or retired is no longer asked again early because of a brief server error.

[99ec2f6] — A reminder that comes due while the bot can't reach Discord is sent once it's back online, instead of being lost.

[d3ef826] — Reminders are no longer sent again and again while the database is busy, or a second time after a restart or `/forget-me` partway through sending several.

[528ae62] — A reminder set with a time in another time zone goes out at that time, instead of hours early or late.

[dc054ee] — Olisar no longer posts its "my mind just went blank" or rate limit message when joining a conversation nobody asked it into.

[de1b977] — When Olisar joins a conversation with a reply that was slow to write, it no longer shows "typing…" for the full time again before sending.

[3e6da06] — Olisar remembers the part of a reply that was sent when the rest fails, and keeps it in order with messages members post in between.

[5b6cfe4] — An emoji inside a channel name, a link, a spoiler or bold text doesn't split the message there.

[6da7742] — A reply over Discord's 2,000-character limit arrives in the order it was written.

[6da7742] — A code block split across messages stays a code block in each.

[85a2fea] — A member can't make Olisar think someone else said something by putting their name on a new line of a message.

[48f4223] — Long replies that Olisar finishes in a second step no longer run two words or list items together.

[84c2058] — Code in a long reply that Olisar finishes in a second step keeps its full indentation where the two parts meet.

[098535d] — Removing a knowledge source while it's being read and adding another no longer gives the new one the old site's passages or error.

[e938613] — Reading a site again no longer deletes what Olisar learned from a page that times out or is briefly unavailable, or from the pages it links to.

[5963f09] — A site's home page is no longer read and stored twice when its address is added without the final slash.

[5963f09] — A capital letter or a port in a site's address no longer stops the crawl after one page.

[5e3215b] — A site whose address redirects, such as from example.com to www.example.com or from /docs to /docs/, is crawled in full instead of coming back as one page.

[c5eadd7] — A source being read when Olisar stops is read again when it starts, instead of showing "Reading" for good. One cut off twice in a row is marked as failed.

[906add2] — Asking Olisar to add a web address that isn't valid gets an answer that says so, instead of a failed tool.

[80e2c4b] — Searching the server no longer turns up what members post after they turn off "Let anyone search my messages", or messages from channels set to not indexed.

[d9766fa] — What those members post in reference and feed channels stays out of searches too. Olisar can still read those channels when it replies.

[c7bde4b] — What Olisar learns about a term in a private channel no longer ends up in the glossary entry everyone's replies use. Entries that already mix the two have to be deleted by an admin.

[7bd1617] — Pinning or editing a message with an image no longer erases Olisar's description of the image.

[c1ac286] — Olisar finds an edited message by what it says now, not by what it said before the edit.

[d3ef047] — Pinning or editing a message with a sticker no longer drops the sticker from what Olisar remembers.

[9be99ed] — Old threads and forum posts are no longer left out of search for good when Discord can't be reached while Olisar reads a server's history.

[9ba267a] — Images from before Olisar joined wait to be described when Gemini is out of quota or down, instead of being skipped for good.

[afc7702] — New threads and forum posts in a channel set to not indexed stay out of search, and ones indexed earlier are removed.

[aaa4153] — `/olisar reindex` skips channels set to not indexed, and their threads, like the console's Re-index all.

[fc398c3] — Indexing a server's history carries on after the database was locked, instead of stopping until a restart.

[4637f8f] — The same goes for a database locked just as Olisar reaches a channel it isn't allowed to read.

[3bdedba] — A member who runs `/forget-me` while a memory replay is being made is left out of the finished replay.

[a6166e1] — An extension command that saves something and then waits on a form, a button, a web request or the model no longer makes every other write fail with "database is locked" until it finishes.

[6c5d0d1] — An impression being written when a member runs `/forget-me` is no longer saved afterwards.

[1429089] — `/forget-me` and Clear memory can no longer delete a message stored at the same moment that happened to be given a just-deleted message's place.

[975e0e5] — A bot that starts before its network is up, or while Discord is down, keeps trying until it connects instead of staying offline until someone starts it by hand.

[3ea3fc3] — A bot whose first connection Discord drops straight away tries again too.

[f8a25b8] — The console then says that Discord closed the connection, instead of "None".

[9e3343c] — Remote access that can't come up at startup is tried again every few minutes, so a server's console gets its public address without a restart.

[edfafc2] — Olisar knows the members of a server it joins while running, or one that was down when it started, and no longer forgets their roles when a server is down at startup.

[3300872] — A server waiting for the operator's approval no longer has its member list stored.

[5eb2e34] — A server Olisar joins while it's starting no longer goes missing from the server switcher.

[2f6d39f] — Resetting the bot's token in Discord while it's running shows "Discord rejected the bot token" instead of a connection code.

[ecd22b6] — A bot that was reset or moved no longer takes over another bot's folder on a different server because it has the name its own used to have.

[5fd795f] — Moving a bot off a server while Olisar is updating that server no longer copies its data partway through or leaves the bot running in both places. The move asks you to try again in a few minutes.

[4693afa] — If the app quits or loses its connection while a bot's data is on its way to a server, the bot stays on this computer until its data has arrived, instead of the app pointing at an empty bot.

[b39dc6b] — Pressing Reconnect just before a move begins no longer starts the bot on this computer during the move.

[db80650] — A Linux server's funnel log shows only the funnel's lines instead of the bot's whole log.

[45306e6] — A bot that restarts partway through an upgrade no longer overwrites the database copy it made before the upgrade.

[7a77a79] — Setting up a server whose Docker came without a `docker` group, as Ubuntu's snap does, no longer fails.

[8a991e8] — On a Windows server, a bot that exits is always started again, even when Windows gives its process id to another program.

[1229b64] — If a Mac or Windows server loses power or the update is killed while a new release is starting, the next launch of the app finishes the update, and goes back to the previous release if the new one doesn't start.

## [2.1] — 2026-11-11

Six things said or did something other than what Olisar actually does. The worst was a security one: the install screen lets you leave an imported extension's capabilities unticked, and saving its code in the editor quietly granted them all back. A waiting server's history was still read and its images described on the operator's Gemini quota, and a few lines in the console and docs described behavior Olisar doesn't have. Separately, when Olisar wrote a reply as two lines, it arrived as one message with a line break in it instead of two messages. Welcome messages did the same with every break, because an extension had no way to send generated text as more than one message.

Olisar assumed every Gemini key was on the free tier. A key with billing on was held to free-tier per-minute caps, measured against free-tier daily limits it would never reach, kept off Gemini's image models, and given no idea what it was spending. Olisar now asks Google which tier a key is on and acts on the answer: a billed key gets Google's Tier 1 per-minute caps, a Usage page in dollars with an optional monthly budget, images from Gemini, and web search on the current models. A free key that runs out for the day is told what the day would have cost with billing on, which is the honest case for turning it on. Web search on a free key had its own problem: only the Gemini 2.5 models have a free search allowance, so every search was refused by the Gemini 3 models first, and each refusal benched one of them for two minutes. And the first time the day's quota really ran out, members got the blank reply and a Report button instead of the rate-limit message.

Google deprecated Gemini 3.5 Flash, the head of the reply chain, and Gemini 3.1 Flash-Lite, the model behind summaries, impressions and image descriptions. The chain now matches Google's current models, and servers set to a model that left it move to its replacement.

The docs had drifted from the code they describe. They called the search index an admin's choice when it's on for every channel, said `/forget-me` erased everything when summaries and the glossary stay, said nothing went to an Olisar server, and listed three built-in extensions that don't ship. Every page is rewritten from the code, to a style guide written down for the purpose, and a paid Gemini key is documented next to the free tier.

Every reply went to the same model, so a "thanks" and a stack trace got the same treatment, and a key with billing on had no way to reach Gemini Pro. Model routing now picks a tier for each reply on servers set to Automatic: Flash-Lite for acknowledgements and banter, the usual chain for ordinary questions, and Gemini 3.1 Pro for code, math and long requests, held to a small share of replies. It's on by default with billing on and off on a free key, where it saves the Flash allowance for the questions that need it. Pro stays the deep model because, tested on a billed key, Gemini 3.8 Flash thinking as hard kept running web searches first and took up to two minutes on a debugging question, where Pro answered in 8 to 14 seconds.

That testing also showed how little a free key really gets. Google grants 20 requests a day on each Flash model and 500 on Flash-Lite, not the 250 and 1,000 Olisar assumed, counts each -latest alias against the model it points to, and doesn't serve the Gemini 2.5 models to newer projects at all, so the Usage page was promising several times the requests that exist. It now counts the day the way Google does, and counts each embedded text as a request, as Google does. A budget set to stop used to tell members to try again in a minute; it has its own reply now. And re-embedding a memory whose text had changed failed every time, paying for the same embeddings every 20 seconds.

Measuring the router against the tier each message actually needs turned up Google's real limits on Gemini Pro for a Tier 1 key: 25 requests a minute, not the 50 Olisar allowed, and 250 a day. Past either, Pro was parked and deep replies fell through to Flash thinking hard, the slow path the deep tier exists to avoid. They're sent as ordinary replies now. The measurements are in `design/model-routing/EVALUATION.md`.

A server's history had nowhere to be seen whole. The memory replay is a fullscreen walk through it, played in Olisar's form: when the server started, its first messages and members, everyone who arrived, its busiest day, the one thing that most belongs to it, Olisar's own arrival, and a closing question whose answer is kept for next year. An admin or co-admin starts one from the Knowledge page. It's built on the bot, not in the console, because a big server takes minutes and the console may close. It reads only what the search index holds, never every message through a model: code counts and picks what's worth reading, and about fifty requests do the rest. Nobody reviews a replay before it plays, so the last check of every quote is strict and drops anything it doesn't clearly pass.

The first replay of a real server showed what a seeded one hadn't. Much of a server's history is GIFs, uploads and stickers, and the replay showed them as links and markers. A busy day whose picked messages all failed that strict last check opened onto a count and nothing else. And Olisar's first reply showed without the question it answered, because it hadn't been sent as a Discord reply. And no pick was chosen, because the judge was shown screenshot filenames and Star Citizen's own vocabulary, and turned all of it down.

Animated avatars played nonstop in the memories around the form, so a ring with a few of them in it never sat still.

Usage's By feature chart always gave its own rows to the same five features, so on a day when chiming in or web search outnumbered the glossary, the bigger feature was buried in the catch-all bucket while the smaller one kept its row. Its bars and the console's progress bars also lost their rounded ends when short, because they were sized by scaling.

Making a replay could stall for minutes after the last moment was found. The next step, choosing what the server is known for, is one long request to Gemini, and the screen showed nothing new while it ran. When Gemini was busy, that request and the one after it could each take several minutes, because nothing gave up on a slow answer. On one busy night it also tried the same busy model again under a second name.

The Direct messages row on the Knowledge page said it was indexing forever. It counted every stored DM as owed to the search index, but a DM with no text, like an image sent on its own, or one from someone opted out of search is never indexed, so a single one kept the row from finishing. Indexing DM history had the same blind spot: it kept picking those messages up again, and enough of them would have stopped it reaching newer ones.

A new member could go ungreeted because one request to Gemini never came back. Text an extension asked for had no time limit, so the stalled request held the welcome until the sandbox stopped it, and the fallback to another model never got a turn. An extension's request now gives up with time left over: a slow model hands off to the next one, and when none answers the extension gets an error it can act on.

A member sent Olisar a DM of word salad, and it answered with the line `call:default_api:react{emoji:🏥}`. Gemini had written its reaction out in its own call syntax instead of making it, and Olisar only recognized calls written the other way Gemini types them. The same day, every DM reply Gemini 3.8 Flash answered took between one and six and a half minutes, because a reply waited on a slow model for as long as Google took.

### New

[17b8395] — Admins and co-admins can make a memory replay of a server from its search index, built in the background by the bot so it keeps going with the console closed.

[17b8395] — A replay pauses when the day's Gemini allowance or the month's budget runs out and carries on by itself afterwards, and Try again picks up a stopped one where it left off.

[17b8395] — The start sheet says what a replay reads and what it costs before anything runs: about how long, and a share of today's allowance on a free key or dollars on a key with billing on.

[17b8395] — A replay reads only the channels indexed on the Channels tab and never a DM or a bot, leaves out anyone who opted out of search or memory, and shows anyone who has left as Someone.

[17b8395] — `/forget-me` takes a member out of every replay, and a replay is redacted again each time it's opened.

[7f944d6] — The Knowledge page has a Replay section that opens the replay fullscreen: the start sheet, remembering, Play, and the chapters played in the form.

[7f944d6] — The Usage page counts a replay's requests as Replays.

[bb5cbab] — The replay says how many of the server's first five members are still here.

[48fc558] — The busiest-day chapter says what the day was about, from a model's read of the messages around it, and moves to the next busiest day when that one isn't safe to show.

[48fc558] — When a crowd arrived on one day, the replay says why if the messages say.

[6b27bec] — Olisar picks the one thing that most belongs to the server, such as a word, a ritual or something members made, and shows how it started and spread.

[ef23dbf] — Every quote a replay will show is checked once more before it can play, and anything that doesn't clearly pass is left out.

[ef23dbf] — The replay's lines about what happened are said in the persona's voice.

[2f51d95] — The form has a remembering shape, and can shrink to a single grain of light.

[8b6bb62] — Background work can ask Gemini for JSON and see what each request cost.

[615f883] — `web/DOCS_STYLE.md` sets how the docs are written: voice, page shape, tables, callouts, terms and what to leave out.

[615f883] — The Models page covers using a paid Gemini key: what billing changes, and what it doesn't.

[1887d0d] — Olisar asks Google whether the Gemini key has billing on, and checks again every few hours.

[ca0b56e] — The key check on API keys and in setup says which: "Works · free tier" or "Works · billing on".

[1110973] — Olisar works out what each request costs from Google's published prices, and what a free key's usage would cost.

[ca0b56e] — On a key with billing on, the Usage page shows money: the month's spend and where it's heading, each model's cost today, today's spend against yesterday's, and spend per day.

[1110973] — A key with billing on can be held to a monthly budget. Past it, Olisar keeps replying on the cheapest model or stops until next month.

[ca0b56e] — The monthly budget is set under API keys, and the Usage page and the sidebar warn at 80% of it.

[1110973] — A key with billing on makes images with Gemini, so Cloudflare becomes optional.

[ca0b56e] — **Make images with Gemini** under API keys turns that off, and shows as needing billing on a free key.

[ca0b56e] — When a free key runs out for the day, the Usage page and the sidebar say what the day would have cost with billing on, with a link to turn it on.

[ca0b56e] — The setup wizard says, for a free key, that Google may use what members send to improve its products, and that billing stops that.

[373e4cd] — Model routing picks a tier for each reply on servers set to Automatic: Flash-Lite for acknowledgements and banter, the usual chain for ordinary questions, and Gemini 3.1 Pro for code, math and long or many-part requests.

[373e4cd] — Routing is on by default with billing on and off on a free key, with a setting kept for each tier, so turning billing on or off brings back the choice made for it.

[373e4cd] — Pro is held to 5% of the last day's replies (at least 3 a day), 10 replies a member a day, and none past 80% of the monthly budget. A deep reply without Pro is sent as an ordinary one.

[373e4cd] — A light reply that reaches for a tool, types a tool call out or comes back empty is answered on the standard tier instead, and nothing the light model asked for runs.

[373e4cd] — Servers still on the seeded default model move to Automatic once; a server set to another model keeps it.

[f337dfb] — **Model routing** and **Use Gemini Pro for hard questions** under API keys, and an **Automatic** option for **Primary model** on Behavior.

[f337dfb] — The Usage page shows replies per routing tier and roughly what routing saved or added against replying with Gemini 3.8 Flash throughout.

[f337dfb] — The test chat shows each reply's tier and the model that wrote it.

[59703e8] — A **When the budget is spent** command reply, for when the monthly budget stops Olisar.

[bfd920e] — `design/model-routing/README.md` records the routing design, what changed while building it, and the tests on a billed key.

[c901860] — Arena tools for routing and billing: a routing probe through the test chat, a Pro-against-Flash comparison, a helper for running the arena on a billed key, routing A/B variants and a Gemini image scenario.

[a754c34] — A 249-message routing evaluation set with a synthetic server handbook, and the criteria it was held to, written before any answer existed.

[75a249d] — `arena/experiments/route_eval.py` answers each message on every routing tier, has Gemini Pro judge the answers, and scores the router against the cheapest tier that was as good.

[75a249d] — `arena/experiments/routing_checks.py` measures Pro's per-minute limit, web search at two thinking levels, and Pro's caps under concurrent requests.

[75a249d] — Four live arena scenarios check routing on the live path: a deep follow-up, a yes to an offer, a run of banter, and an unrelated question after a deep answer.

[bbaed60] — `design/model-routing/EVALUATION.md` records the routing evaluation: what each message needed, Pro's worth on deep replies, the light tier's guardrails, a 3-rep A/B and the live lane.

[bbaed60] — `arena/experiments/routing_eval/labels.jsonl` holds every answer the evaluation judged, with its cost, time, models and verdicts.

[2a9e5a3] — `host.generate({ split: true })` resolves to the messages Olisar would send the text as, one to three, instead of one string.

[2a9e5a3] — `host.discord.send` takes an array of strings and posts each as its own message, with a typing indicator before each from an event handler, and counts the array as one post toward the rate limit.

### Changed

[615f883] — Every docs page is rewritten from the code, in the console's Docs tab, on the docs site and in DOCUMENTATION.md.

[495c272] — The reply chain starts on Gemini 3.8 Flash, then Gemini Flash (latest), Gemini 3.6 Flash and Gemini 2.5 Flash. The Flash-Lite half is Gemini 3.5 Flash-Lite, Flash-Lite (latest), Gemini 3.1 Flash-Lite and Gemini 2.5 Flash-Lite.

[495c272] — Gemini 3.5 Flash and Gemini 3 Flash Preview have left the chain. A server set to either moves to Gemini 3.8 Flash or Gemini 3.6 Flash, and so does a `GEMINI_CHAT_MODEL` naming one.

[495c272] — Summaries, impressions, the glossary and image descriptions start on Gemini 3.5 Flash-Lite. Gemini 3.1 Flash-Lite stays in the chain until Google turns it off, no earlier than May 7, 2027.

[495c272] — A spent budget set to keep replying falls back from Gemini 2.5 Flash-Lite to 3.1 and 3.5 Flash-Lite, since Google only serves the 2.5 models to projects that used them before.

[1887d0d] — On a key with billing on, Olisar's own per-minute caps rise to Google's Tier 1 figures, 1,000 a minute for each Flash model and 4,000 for each Flash-Lite, so a busy server stays on its best model.

[ffcf79d] — Web search on a key with billing on runs on the chat chain.

[b00e1eb] — On a key with billing on, a server's web-search cap counts the month, 3,000 searches by default.

[ca0b56e] — Behavior shows **Web searches per month** instead of per day for a key with billing on.

[692e5dc] — The daily self-test checks every model in the chain again, history backfill describes two images per pass instead of one, and up to four images are described at once.

[a705e53] — The docs, README and landing page describe running Olisar with billing on alongside the free tier, and no longer say there's no paid option.

[181c749] — The docs say a new line in a reply starts a new message, and which replies stay whole.

[96e6c2b] — The docs describe slash-command wording, the Activity log, indexing in servers waiting for approval and editing an installed extension as they work after this release's fixes.

[68c2cec] — The Gemini client can ask each model for a thinking level, and records which models answered a reply and what it cost.

[45c29a2] — Each text in an embedding batch counts as one request against the per-minute and daily limits, as Google counts it.

[d440f9d] — A -latest model counts against the daily limit of the model it points to. Once that model is used up the chain skips both, and Usage counts the limit once.

[ff5ec58] — The console doesn't show the -latest aliases: their requests count in the model they point to, and the Primary model picker doesn't offer them.

[45e767a] — Daily limits are the ones Google grants a free key: 20 on each Flash model and 500 on Flash-Lite.

[45e767a] — A model Google doesn't serve to the key's project is left out of the chain and the day's allowance, and Usage shows it as **Not on this key**, as it does free web search when neither Gemini 2.5 model is served.

[373e4cd] — A server's **Primary model** can only be Automatic or a model in the chain, so it can't send every reply to Pro.

[f6bfebc] — The docs and product brief cover model routing, shared -latest limits, the budget reply and how embeddings are counted.

[eae3086] — With billing on, Olisar sends Gemini 3.1 Pro at most 20 requests a minute, under the 25 Google allows a Tier 1 key.

[e8fcdc6] — Model routing under API keys has one help line, "Automatically routes to the best model for each request.", with billing on or off.

[b028fad] — An animated avatar in a memory, on the final server screen or in a replay, shows its first frame and plays only while the memory is hovered.

[d677ef5] — Usage's By feature chart gives a row to the range's five busiest features, largest first, and lists the rest under a last row named Other instead of Everything else.

[d677ef5] — By feature's colors go by position in the ranking, so a feature's color can change between Today, 7 days and 30 days.

[d677ef5] — By feature calls Olisar describing posted images Image descriptions instead of Image, and calls untagged requests Uncategorized instead of Other.

### Fixed

[bc8bc14] — The messages a replay quotes keep their GIFs, uploads and stickers, instead of showing links and markers like `[sticker: Wave]`.

[7105746] — The replay shows those GIFs, images and stickers under each message.

[7105746] — The replay says "1 person", not "1 people", wherever it counts people.

[bc8bc14] — Opening the busiest day's memory shows that day's messages that pass the last check, topped up from others that day, instead of only how many there were.

[bc8bc14] — The last check passes a message that's only a GIF, image or sticker, unless what it shows isn't fine.

[bc8bc14] — Olisar's first reply shows with the message it answered when the reply wasn't sent as a Discord reply.

[ce47625] — Olisar's pick counts only what members wrote, so a screenshot's filename or a link can't make "star" or "png" a candidate.

[ce47625] — Olisar's pick leaves out the public vocabulary of the game or topic a server is about, which every server about it shares.

[ce47625] — A thread named for an event that comes round again can be Olisar's pick, where before its name ruled it out like a channel's.

[c400363] — A replay quotes what someone wrote under an image without the caption Olisar wrote for the image, which it showed as part of their message.

[23b5ce6] — One of the first five who said hello with a sticker, a GIF or an image is labeled "A sticker: Wave", "A GIF" or "An image" instead of an empty quote, and a long first message is cut at a word.

[b296278] — An event with its own threads, or a weekly ritual, can be Olisar's pick when its host posts up to 60% of what's said about it. The cap was 35%, as for a word, and most events have a host who posts more than that.

[091c1a2] — The API keys page asks Google about billing each time the Gemini key is typed, saved or removed, instead of showing an answer up to a day old. Turning billing off used to go on showing "Works · billing on".

[ffcf79d] — Web search on a free key runs on Gemini 2.5 Flash and Flash-Lite, the only models Google lets a free key search with. Each search used to be refused by the Gemini 3 models first, which benched them for two minutes and left the next reply to a weaker model.

[5934411] — The first time the day's quota runs out, members get the rate-limit reply instead of "…my mind just went blank there" and a Report button.

[b00e1eb] — A server's web-search cap counts that server's searches, not every server's combined.

[181c749] — A reply Olisar writes on two or three lines arrives as that many messages. Lists, quotes and longer blocks still arrive as one.

[181c749] — The **When rate-limited** and **When it draws a blank** replies are sent as one message, laid out the way you wrote them.

[d8cbb6b] — Saving an imported or marketplace extension's code in the editor keeps the capabilities you left unticked when you installed it turned off. A capability the edit adds is granted, as it is for an extension you wrote.

[287f953] — Slash-command confirmations like `/ping` and `/olisar watch` use the command replies of the server they're run in, not the main server's everywhere.

[0447d60] — The dialog for turning off a channel's indexing says that turning it back on reads the history back in, which is what happens.

[d08d3a5] — The line under a respond channel no longer says Olisar may chime in there; only channels set to both can.

[eea4c9b] — Servers waiting for your approval no longer have their history indexed or their images described, so they don't spend Gemini quota.

[eea4c9b] — A server the bot has left no longer holds up history indexing for the others while its channels were still unfinished.

[0fbc82e] — The Activity log on the Knowledge page shows only for the operator. Other admins saw "Nothing recorded yet." because the request was refused.

[0fbc82e] — When the Activity log can't load, it says so and offers to try again instead of showing an empty log.

[615f883] — Links in DOCUMENTATION.md to a section whose title has "&" in it go to that section.

[615f883] — A Setup page on the docs site can be retitled without breaking the build, and its headings are the same size as every other page's.

[32b8b80] — Re-embedding a memory whose text changed works. It failed every time, and the background pass paid for the same embeddings every 20 seconds.

[d5b2ac9] — The daily self-test calls a model Google doesn't serve to newer projects untested rather than failed, ending a false alarm in the log every day.

[40a8964] — Arena live-lane runs set up their channel again, waiting for the bot to see a new channel before setting its mode.

[59703e8] — A spent budget set to stop sends its own reply instead of the rate-limit one, which told members to try again in a minute.

[c4b2bc6] — While Google has Pro parked for the day or the minute, a deep reply is sent as an ordinary one instead of coming from Gemini 3.8 Flash thinking hard.

[1065faa] — The arena's A/B report reads each dimension against the noise of the runs that scored it, so a delta from 6 runs no longer reads as sure as one from 36.

[3e08eef] — A quota test no longer fails for the two hours after Google's daily reset.

[2a9e5a3] — A welcome message Olisar writes in two or three beats arrives as that many messages, not one message with line breaks in it.

[1ec94d5] — Short bars keep round ends like long ones, in By feature's legend and in the progress bars for channel indexing and update downloads.

[1ec94d5] — Usage's quota meters round the left end of their fill to match the right.

[5cae432] — A replay asks the next model when one takes too long to answer, instead of waiting minutes on a busy one.

[5cae432] — After a model fails because it's busy, Olisar skips it under its other name too, instead of asking the same model again as gemini-flash-latest.

[dae4817] — While a replay picks what the server is known for, the remembering screen says so instead of staying on the last moment found.

[65d5c37] — The Direct messages row on the Knowledge page says done once every DM that can be indexed is.

[65d5c37] — Indexing DM history passes over the DMs it will never index instead of reading them again every 40 seconds.

[e9ff152] — Text an extension asks Gemini for takes at most two-thirds of the time its handler has left and moves to the next model when one is slow, so a welcome message still goes out when the first model stalls.

[7c43cdf] — The bot's log records when an event hook such as Welcome runs and how many messages it posted.

[d8fc40c] — An extension's event post keeps its embed, buttons and files when its text is blank.

[04ea3ed] — A reaction or other tool call the model writes out in Gemini's own call syntax is made or asked again instead of being sent as the reply.

[6f0825c] — A reply gives each model 60 seconds to answer, then asks the next one in the chain.

## [2.0] — 2026-10-01

Ask Olisar to DM someone and two things happened: the DM went out, and then it wrote "done". Every path through the reply pipeline ended in text — if the model produced none, the pipeline forced an answer out of it, and failing that the user got the blank fallback and a Report button. Its own style notes have asked it to react instead of replying since 1.4.4, and it could not.

Now it can. Olisar reacts to the message and stops there, after doing what was asked or when a message only needed acknowledging at all. Going quiet is the failure this risks — from the channel, a bot that decided to say nothing and one that crashed look the same — so silence is refused unless it has been earned: the reaction has to have landed, there has to be a message to react to, and a turn that looked something up still owes what it found.

Changing anything about Olisar also meant opening the console. You can now ask it in Discord instead: its persona and system prompt, how and when it joins in, its command replies, its knowledge sources, the search index and glossary, and a member's impression. The tools that make those changes are only handed to the model once a conversation turns to settings, so every other reply costs about what it did before.

Olisar could find a past message but couldn't point to it. Search came back with a link to every hit, and Olisar was told to keep it to itself unless someone asked where something was posted. Now when an answer comes from one message, the link comes with it, and clicking it opens the message.

Linking as a matter of course meant fixing what search had been doing all along. It read every channel Olisar could, whatever the person asking could see, so a member asking about something posted in a staff channel was told what was said, who said it and when. The older messages Olisar recalls weren't even limited to the server. Both now stop at what the asker can open.

Every release went to every install at once, and four since 1.0 needed a fix the same day. There's now a beta channel: early builds of the next release go to the installs that opt into them, and a release reaches everyone else once it's done. Versions change shape with it. From 2.0 on a stable release has two numbers, 2.0, 2.1, and the betas leading up to one count up to it: 2.0.beta-1, 2.0.beta-2, then 2.0.

The console itself was cards inside cards. Every group of settings sat in a bordered box, and every input in it was a bordered box too, so a page was mostly edges. Groups are now a heading and a thin rule, with each setting on its own row, and the controls are the only things with a border.

When something went wrong, the way to tell the Olisar team was two clicks behind a gear, and it opened blank. The screens where people actually get stuck now link to it, and the form arrives filled in with what just happened.

An install could hold several bots, but only one of them was ever online: switching stopped the bot you were on and started the other, and the switcher itself had been taken out of Settings. Keeping two bots online meant putting one on a cloud server, and a second bot on a server meant creating and setting up a second server.

Every bot on the desktop app now runs at once, each in its own process with its own data, keys and sign-in, so one bot can't read another's settings, take another down when it crashes, or slow it down. The console still shows one bot at a time, and switching only changes which one. A server can host several bots too: putting a bot on a server another of your bots already uses needs nothing new from you, and each gets its own install there.

The console had grown a description under nearly every setting, and many of them restated the label above them. Someone went through every page marking what to cut, and most of this release's console changes are that: shorter copy, and a few controls that said the same thing twice. Two of the proposed lines would have been wrong, so they say what Olisar actually does instead. The docs got the same pass: they were set like a settings page, small and tight, and now read like documentation.

Setup showed four steps whichever way you chose to host Olisar, so two of the three choices fit their own setup into a step shaped for another. Each choice now has the steps it needs.

Updating could leave the console on the version before it. The page was kept by the browser and reused without asking the server, so after 2.0.beta-2 the desktop window ran the old console against the new backend. The console's page is now checked with the server every time it loads.

Olisar could answer the same message twice. A question asked by name that took more than about 15 seconds to answer still looked unanswered to the part of Olisar that joins conversations on its own, so a second reply could land under the first. That same part never counted its replies toward the hourly limit, and never checked whether the person was someone Olisar is set to ignore.

Setting Olisar up took eight fields and three trips to the Discord Developer Portal, and the wizard never mentioned one of them: inviting the bot. You'd finish setup, sign in, and be told Olisar wasn't in any server, with no link to fix that. Most of what the portal was visited for can be read from the bot token, so setup now takes the client ID from it, turns the intents on through it, and builds the invite link from it. What's left to paste is the token, the client secret and a Gemini key, and each step ticks itself off once it's done.

Finishing setup didn't mean Olisar worked. Every channel starts off, so a server it had just joined heard nothing from it and nothing said why. A bot Discord refused over an intent looked the same as one switched off, and landed its operator on a screen saying it wasn't in any server. A saved key showed as set whether or not it was right. The console now says what's left and what's wrong, and where it can, fixes it.

Operators bring their own Discord bot and name it, but Olisar kept calling it Olisar. A bot called Everest introduced itself as Olisar in every new server, didn't answer to "everest", and sat above slash commands that said "Ask Olisar something." The console said Olisar on nearly every page. A new server now starts from the bot's own name, and the console and the command list use that name wherever they mean the bot. Olisar is still the name of the app, the console and the team, and servers that already exist keep their persona as it is.

The console's status chips had drifted into five styles whose colors didn't agree. Something in progress was blue in one list, amber in another and the accent color in a third, and a banned extension was amber on the page where a banned publisher was red. They're now one chip, where each color means one thing, and every chip has an icon so the color is never the only thing saying it.

The server panel had an Update button that moved the VM onto the newest release by hand. Since 2.0 the app does that itself whenever it starts up on a newer version than the VM, which is every launch after it updates, so the button only repeated it. The server now moves when the app does.

A bot added to a server another bot already ran on borrowed that bot's Tailscale key. That key had already been used once, and was often single-use or expired by then, so the new bot never got a web address. Setup finished as if it had, and "Open console" opened `http://127.0.0.1:8000`, an address that only means something inside the server. Each bot now brings its own key, a deploy that doesn't get an address says so, and the server panel takes a new key without anyone editing files on the server.

Resetting a server-hosted bot's configuration didn't reset where it was hosted. The console reopened it on the screen for connecting to an existing server, and going back from there to set it up on this computer instead finished on the server panel, saying no server was configured, with the bot never started. A reset now starts a bot over the way a new one starts.

First run happened in a small card in the middle of an empty window: the setup wizard, then the server panel or sign-in after it. They now share one screen, with the wizard on the left, the docs a click away beside it, and on the right a slowly turning form that changes with each step and reacts to what setup is waiting on.

A server running healthy was a list of status lines, and the bot kept no record of most of what it did there. It now keeps one. Once Discord lists the server's sign-in address, the panel moves into the corner and the window shows what the bot has been up to: who it answered and how, who joined, what it learned about people and about the server, and what it read.

Toasts piled up in the bottom-right corner, over the save bar and the Test chat button, which each needed rules to lift them out of the way. Several at once grew into a column up the screen, and a confirmation's timer ran down whether or not you were reading it. They now stack in the top-right corner the way Base UI's toasts do: the newest on top with the older ones tucked behind it, spreading out and holding still while you point at them.

After the app started, Settings → Bots listed every bot but the one on screen as starting, and kept saying so until you opened one of them. The window opens as soon as the bot you're looking at is up, a moment before the others are, and the console read the list of bots once, then kept it. The list is now read again every couple of seconds while any bot is still starting, and every time Settings → Bots opens.

Installing an update from the desktop app changed a button to "Installing…", and a minute later the window vanished. In between, the console stayed usable on a backend that was about to stop, and a page with unsaved edits could hold the quit open, which left the app with no window, no tray and no backend, and no update. An update now takes the window while it runs, shows each step and what's left, and can be cancelled while it downloads.

A bot's web address came from the device name typed during setup, and nothing in the app could change it after that. Settings → Remote access now renames it, for a bot on this machine or on a server. Discord refuses sign-ins at the new address until it's registered there, so the pane shows the new redirect URL and ticks it off once Discord lists it.

A welcome message was written from the persona and the new member's name, and nothing else. Olisar reads the room when someone calls it in a channel, but the greeting never saw the channel it went into, so it came out the same in the middle of a conversation as in an empty channel, and could describe a room that wasn't there. Welcome now writes it the way a reply in that channel would come out, and extensions can do the same.

The Usage page counted the wrong day and never showed the limit that actually stops Olisar. Google resets each model's daily limit at midnight Pacific, and Olisar counted days in UTC, so for seven or eight hours every evening the page started a fresh day while Google was still counting the old one. It compared this morning with the whole of yesterday, drew a tokens-per-minute cap that wasn't Google's, and a model Google had turned away for the day was asked again every two minutes until midnight.

What stops Olisar replying is the daily limit on each model it falls back through, so that's what the page now leads with.

Before 2.0 ships, everything since 1.5 went through another pass, with a bot set up from scratch in a test server and the console driven the way an operator drives it. It turned up a tool PIN anyone could keep guessing by asking again, cross-site requests that still reached each bot's own port after the gateway stopped them, a VM update that could move a server back onto 1.5, a marketplace extension that became trusted once its listing was yanked, and a Save button that had quietly stopped checking its fields when the console dropped its cards. Those, and the smaller things found around them, are fixed below.

Powering a bot down from its console on a server stopped it in Discord and left the desktop app on the screen of what the bot has been doing, still marked Running. The desktop app now comes back to the server panel and says the bot is powered down, with a way to turn it back on without stopping the server.

After an update, the desktop app said which version it was on and nothing about what had changed; finding out meant going to GitHub for the release notes. The first time it opens on a new stable release, a card in the corner now shows the release's main changes with a link to the full notes, and stays until it's closed.

A security review found six things bad enough to fix before anything else ships. Anyone could add a public bot to a server of their own and, with Manage Server there, sign in to the console and read every server's audit log and logs, or wipe other servers' memory. Any member could get a reply to ping @everyone. An extension could reach the controls that only work on the operator's machine by bouncing a request off a redirect, or replace /killswitch with a command of its own. The marketplace registry handed developer access, or another publisher's handle, to whoever asked for it. And a reply that saved something held the database through its model calls, so other members' messages were dropped while it ran.

Servers someone else adds now wait for the operator, and one server's admin reaches only that server. Crowd pings are off until a server's admin turns them on. Being on the operator's computer is no longer enough to reach its machine-only controls: the desktop app holds a token for them. Extensions can't take Olisar's command names, the registry wants proof of the key and runs the Discord check for its verified badge itself, and a reply lets go of the database after each tool.

The same review found a longer list that needed a precondition to exploit, or that members would feel as slowness. Extension code could outrun its limits (one backtracking regex held a sandbox thread for days, and merely previewing an import was enough), post into other servers, borrow the names of Olisar's own tools, switch itself on everywhere, or be replaced by an update someone else signed. The knowledge-base crawler could be steered onto the operator's network by a name that resolved differently the second time. Anyone sharing a server with the bot could DM it to read the home server's knowledge base, have it DM strangers, or spend the whole install's quota, and "stop remembering" missed what they said afterwards. The registry let a republish undo a yank and let one publisher overwrite another's stored bundle. Every reply sorted its channel's whole history, and erasing a member's data locked the database long enough for other members' messages to be dropped.

Extension code now runs in separate processes the bot can stop, and extensions answer to the server they run in. Crawls connect only to the public address they checked. Guild data stays with members of that guild, and replies, images and DMs come out of per-member budgets. The registry keeps versions, yanks and bans as they were published. The hot queries read from indexes, memory is searched one server at a time, and erasing happens in small batches. The desktop app moves to a supported Electron, which needs macOS 13.

The landing page still described 1.x: it called every bot Olisar, said all data stayed local, and pictured a console that no longer looked like that. It's rebuilt in the console's own design, around a live example conversation and working pieces of the console, and says plainly what the free tier limits and what goes through Gemini. The public docs had drifted from the console's Docs page too, in layout and in three paragraphs of content; they're generated to match it again.

### New

[f3e8f10] — A manual workflow, Point :latest at a release, puts the server image's `latest` tag back on a stable release without rebuilding it.

[c6d7bd8] — Settings → Updates picks a channel: Stable gets finished releases, Beta gets early builds of the next one and every stable release as it ships.

[c6d7bd8] — Switching from Beta to Stable keeps the beta you're on until a newer stable release is out, instead of taking you back to an older version.

[c6d7bd8] — Installing a beta by hand puts the app on the Beta channel.

[c6d7bd8] — A server-hosted bot's VM follows the app's channel, and the app never moves it to an older release than the one it runs.

[a3933dc] — When an answer comes from one specific past message, found by search or remembered, Olisar pastes that message's link, which opens it in Discord.

[a3933dc] — A message link Olisar wasn't actually given is removed from the reply before it's sent, so a mistyped or made-up link never goes out.

[a3933dc] — The test harness has a scenario for it: an answer that lives in another channel should come back with the link, and the small talk after it without one.

[d0311f6] — Olisar can read and change its own settings when asked in Discord, covering everything on the Persona, Behavior and Command replies pages.

[d0311f6] — It can add, re-read, reschedule and remove knowledge sources, rebuild or clear the message search index, mine the glossary or delete entries from it, and rebuild a member's impression.

[d0311f6] — A change made from chat shows in the Activity log under the member who asked, with the previous value kept.

[3f0e9e1] — Access picks, per server, which of Olisar's actions need the tool PIN; changing its own settings from Discord is the first, on by default, and refused while no PIN is set.

[3f0e9e1] — `OLISAR_PIN_GATED_TOOLS` still puts the PIN in front of tools no action covers.

[f2fa419] — Olisar can end a turn with a reaction and no message, after sending a DM, posting to another channel, remembering something, or setting a reminder.

[f2fa419] — A message that only needs acknowledging — "thanks", an FYI — gets a reaction rather than a reply written to have replied.

[f2fa419] — Settings → Behavior → Model & tools turns it off per server; off, every turn ends in words.

[f2fa419] — A turn answered with a reaction is recorded, so the next reply doesn't read it as having been ignored and do the thing twice.

[1e2c722] — The test harness observes reactions, with six scenarios covering the silent turns and the question that must still get an answer.

[ae7cbcb] — A failed server deploy in setup offers to send the error and the end of the install log to the Olisar team.

[ae7cbcb] — Connecting or reconnecting to an existing server, and the last step of setup, offer a report when they fail, and a Tailscale failure offers to ask the team.

[ae7cbcb] — The access-denied, no-servers and suspended screens can reach the Olisar team; the suspended screen said to contact them and gave no way to.

[a8109fb] — Someone refused at sign-in can send that message from a remote console too, for an hour after the refusal, and it never carries the install's logs.

[ae7cbcb] — A page that crashes, or fails to load again after Try again, has a Report button that arrives with the page and the error written in.

[ae7cbcb] — Settings → Logs sends what it shows with a bug report.

[ae7cbcb] — Test chat can report a reply that wasn't right, with what you said and what it answered.

[ae7cbcb] — A failed or rolled-back server update stays on the server panel, with a link to report it, instead of appearing as a toast when the panel opens.

[ae7cbcb] — Every docs page ends with a way to ask the team about it.

[ae7cbcb] — The command palette finds Feedback when you type "report a bug", "contact the team" or "help".

[04700db] — Every bot on the desktop app runs at the same time, each in its own process; switching bots in the console changes which one it shows and never stops one.

[04700db] — With two or more bots, the top of the sidebar shows the bot on screen and whether it's online, with a menu to switch or add one; the sign-in, setup and server screens carry the same menu in their top-left corner.

[04700db] — Settings → Bots is back: open, rename, move, reset or delete any bot, and pick which one opens on launch.

[04700db] — A bot that can't start says so with the end of its output and a Retry, and the others keep running.

[04700db] — Setting up or moving a bot onto a server offers the servers your other bots already run on, with no new VM, SSH key or Tailscale key to set up.

[04700db] — Reconnecting to a server that runs several bots asks which one this is.

[6804316] — Knowledge's source, glossary and activity lists stop after a few rows and scroll, with a fade at whichever edge has more past it.

[6804316] — The member portal's remote-access warning links straight to Settings → Remote access.

[22bbe45] — Setup turns on the Message Content and Server Members intents itself, which Discord allows for any bot in fewer than 100 servers.

[fd49f6d] — When Discord won't let setup turn an intent on, setup links to the switch on the Bot page and waits until it's on.

[22bbe45] — Setup makes the Add App button on the bot's Discord profile add the bot, when it's still on Discord's default of adding only the bot's commands.

[fd49f6d] — Setup has an Add to Discord step with the bot's invite link, which asks for only the seven permissions Olisar uses, and moves on once the bot has joined a server.

[fd49f6d] — The client secret and Gemini key are checked as they're pasted.

[fd49f6d] — Setup ticks off each redirect URL once it's registered in the Developer Portal, and links straight to that app's OAuth2 page.

[d21c6b4] — The server switcher can add Olisar to another server, or copy the invite link for whoever manages it.

[d21c6b4] — "No servers yet" has a button that adds Olisar to a server, and opens the console once the bot joins.

[d26bc50] — A Get started list under the server switcher shows what a server still needs, a channel to reply in and the Gemini key, and ticks each off once it's done.

[d26bc50] — The Channels page warns while Olisar replies in no channel.

[63ffd71] — When Discord refuses the bot, the console names the intents that are off instead of calling the bot offline.

[63ffd71] — Turn on and reconnect, on that screen or the sidebar's bot card, switches the intents on where Discord allows and restarts the bot.

[021e6ae] — A server-hosted bot's control panel shows the redirect URL its console needs, and ticks it off once it's registered.

[021e6ae] — The control panel says when Discord refuses the server's bot over an intent, and can turn it on and restart the bot.

[31d8676] — The API keys page checks each key with its service and says whether it works, whether it's the one you typed or the saved one.

[31d8676] — A Cloudflare token that can see its own account fills in the account ID.

[9fca613] — The server control panel takes a new Tailscale auth key when its console has no address, and restarts the bot on it.

[2fb6045] — Setup, the server panel and sign-in share one screen: the steps on the left, and on the right a 3D form that changes with each step.

[2fb6045] — The docs open in a drawer beside setup, from a rail that also holds Settings.

[2fb6045] — A server running healthy, with its sign-in address listed, shows what its bot has been doing around the form: who it answered and how it was called, who joined, impressions, saved facts, glossary entries, its status, knowledge sources, reminders, images and the health check.

[2fb6045] — Clicking one of those opens it in full, such as the message a reply answered along with the whole reply.

[2fb6045] — The server panel shows how long the server has been up.

[47c72b5] — The bot records how each of its replies was called and which message it answered, when members joined, how many members the last roster sync found, and the statuses it sets and images it draws.

[47c72b5] — The desktop app reads a server bot's recent activity over SSH, never including a DM or anyone who opted out of being remembered.

[55b26c2] — Installing an update from the desktop app takes over its window until it restarts, with each step, the download's progress, and a Cancel while it downloads.

[55b26c2] — While an update downloads, a page with unsaved edits gets a warning, so Cancel can still get back to them.

[55b26c2] — A failed update says which step failed and what went wrong, and offers Try again, the installer, or the way back to the console.

[55b26c2] — After an update, the console says which version the app opened on.

[390cb7d] — Settings → Remote access renames the bot's Tailscale device, which moves the console to a new address.

[390cb7d] — The server panel's Settings has a Remote access section, which renames a server bot's device the same way.

[390cb7d] — After a rename, Remote access shows the new redirect URL to add in Discord and ticks it off once Discord lists it.

[b33d67b] — `host.generate` takes a `channelId` and writes as if the bot had been called in that channel, from its name, topic and recent conversation and the server's glossary; built-in and locally-authored extensions only.

[7b730a4] — Olisar learns each model's daily limit from the first time Google turns it away for the day, since Google no longer publishes them.

[27b92f4] — The Usage page lists every model in the fallback chain in order, with whether it's replying, on standby, resting or used up, and what's left of its daily limit.

[0e87a2b] — Each Activity log entry has a Details section with every changed setting's old and new value, and a change asked for in Discord says so.

[f8bbfe9] — Settings → Remote access asks for a Tailscale auth key and device name when the bot has no key saved, so a bot set up without remote access can turn it on without a reset.

[72b33ef] — Holding Enter or Space on the power button powers the bot down, the same as holding the pointer.

[c0965f0] — The first time the desktop app opens on a new stable release, a card in the bottom-left corner shows the release's banner, its headline changes and a link to its full notes.

[c0965f0] — The card stays until its × closes it, including across restarts, and takes the place of the "Updated to" toast for that release.

[df3a4b2] — An install coming from 1.5, or from 2.0.beta-1 or -2, which recorded no version, counts as updated, so it gets the card and the "Updated to" toast.

[76118c4] — A stable release can't be tagged without its What's new card: the release workflow checks for it before it opens the draft release.

[76118c4] — `scripts/whats_new.py add` makes a release's card from its poster, and `check` tests it the way the release workflow does.

[e15dc11] — A server someone other than the operator adds the bot to waits for the operator's approval, with Approve and Leave server at the top of the console.

[e15dc11] — Setup warns when the bot's Public Bot setting is on, since anyone can then add it to their server.

### Changed

[1347c55] — Docs prose runs as wide as the tables under it, in the console and on the docs site.

[1347c55] — The docs site renders at the console's default 110% size.

[76af7c7] — The landing page's "Not the admin?" act is replaced by one on the console: its extensions and settings, over the Behavior page on a pane of glass.

[3bc0045] — The landing page's profile figure cycles through six example bots, each with its own picture, name, status and About me, in a new order on every load.

[3bc0045] — The landing page's example conversation shows its members' pictures, and its bot is called Olisar.

[fc5bd5f] — The landing page is rebuilt as one hairline grid, with a live example conversation, working Channels, Behavior and hosting controls, and an FAQ.

[fc5bd5f] — The landing page's Download links the latest stable release for the visitor's OS, with each build's requirements in its menu.

[5a42d6c] — The docs site renders the way the console's Docs page does: two panes, the console's type, callouts and lists.

[5a42d6c] — The docs site picks up three changes the console's docs had and the site was missing.

[42d5291] — Powering a server bot down from its console shows Powered down on the desktop app, with Turn on, and leaves the server running.

[42d5291] — Reconnect on the server panel is in the menu on the three-dot button.

[ce98ef9] — The notes on the connect, reconnect and Move bot screens show a check, like every other tip.

[9373627] — When the Usage page's live numbers stop updating, it says it can't reach the bot, the same as the search index card.

[fb125b3] — In the member portal, Resume now is a button under the pause notice instead of beside it.

[4d31b08] — The first tooltip waits a moment before it shows; after that, moving to another control shows its tooltip at once, gliding over from the last one.

[4d31b08] — The Settings close button's tooltip shows Esc as a key.

[c6121a5] — Bot power, the web link, who's signed in, and Settings and Log out are in a drawer at the bottom of the console's sidebar, opened with a tap or by dragging it up.

[c6121a5] — Closed, the drawer still shows whether the bot is online.

[d00b7e0] — The closed drawer shows the bot's status as a badge, and its top edge glows in the badge's color.

[d00b7e0] — While the bot starts or stops, a light slides back and forth along the drawer's edge, and while it's rate-limited, the glow breathes.

[92b23a5] — While the bot starts, updates or stops, the light is a stretch of the drawer's border that runs along it, around both top corners and down the sides, instead of a glow sliding straight along the top and off past the corners.

[b522f79] — A server's own console says Updating in the sidebar drawer while the desktop app moves the server onto a new release, and keeps saying it while the new version starts.

[296e0c0] — Settings → General no longer describes the Size control.

[c6d7bd8] — Stable versions have two numbers from 2.0 on, and a beta is numbered after the release it leads up to, as in 2.0.beta-1.

[c6d7bd8] — Betas are published as GitHub pre-releases, and the server image's `latest` tag only moves for a stable release.

[c6d7bd8] — The Windows installer is uploaded with `gh`, like the macOS one, rather than by electron-builder.

[a3e92ef] — The app applies a release to your server itself whenever it starts up on a newer version than the VM, which is every launch after it updates itself.

[a3e92ef] — Reconnecting to a VM, or switching to a server-hosted bot, brings that server up to this build too.

[a3e92ef] — The control panel reports an update it didn't start: **Updating…** while it runs, and the outcome when it lands, instead of reading the restarting container as a server that fell over.

[a3e92ef] — The VM's daily update timer is gone, and its systemd units are removed from servers that still have them on the next connect, deploy, or re-bootstrap.

[ed004dd] — Console pages group their settings under a heading and a rule instead of in cards, with each setting's name and description on the left and its control on the right.

[ed004dd] — A switch no longer repeats its setting in a caption beside it, and the two switches on Behavior that were both called "Enabled" are now "Speak up on its own" and "React with emoji".

[ed004dd] — Members and the extension marketplace are lists instead of grids of cards.

[ed004dd] — Usage shows today's four figures in one strip and its charts in panes split by a rule.

[ed004dd] — Behavior puts Proactivity and Passive reactions straight after Engagement, and Persona keeps style notes and the bio in one section.

[ed004dd] — Command replies splits slash commands from the replies Olisar sends on its own, and shows each reply beside its Discord preview.

[ed004dd] — API keys lists Cloudflare before UEX.

[04700db] — Each bot keeps its own console sign-in, so switching back doesn't ask you to log in again; bots other than the first are signed out once by this update.

[04700db] — A bot's uploads, Tailscale device and logs live in its own folder; the first bot's stay where they were.

[04700db] — Quitting the app waits for every bot to sign out of Discord, and an update on Windows waits for them before it installs.

[04700db] — Updates of different bots on one server take turns instead of running at once.

[04700db] — If more than one bot had remote access on, all but one get a Tailscale device of their own, and a new web address with it.

[6804316] — Docs has a larger body, more space between paragraphs, headings and lists, and no "On this page" index; the article takes its width.

[6804316] — Server type's unset option is called Automatic.

[6804316] — Eagerness no longer offers "off", since the Speak up on its own switch is the off; a server that saved "off" shows as switched off.

[6804316] — Number fields no longer carry a Reset button; each still shows its range and default underneath.

[6804316] — A knowledge source shows its status beside its name, and only when it isn't Ready.

[6804316] — Settings → Bots shows a bot's status only when it isn't online, and drops the Default chip that repeated the Open on launch star.

[6804316] — Command replies' text boxes are at least as tall as the Discord preview beside them.

[6804316] — Channels' Set all and Index all pickers line up with the columns they set.

[6804316] — The sidebar's server picker is as wide as everything else in the sidebar.

[6804316] — Usage calls the daily model self-test Health checks instead of canary.

[6804316] — Descriptions on Persona, Behavior, Command replies, Access and Knowledge are shorter, and several that restated their label are gone.

[6804316] — Name triggers say they aren't case sensitive, and Web search says Google's free search quota can run out for the day.

[9da31c7] — Setting up Local shared hosting has its own Remote access step for Tailscale, which lists both redirect URLs to add once remote access is on.

[9da31c7] — Setting up Server hosting keeps the API keys step ahead of Deploy, and a server can't continue past it without a Gemini key.

[9da31c7] — A bot token Discord rejects says so beside Test token, where a working one says who it's connected as.

[9da31c7] — Settings → Bots keeps a bot's name to one line, and shows where a server-hosted bot runs when you hover its name.

[9da31c7] — The server control panel only mentions its version when an update is available.

[fd49f6d] — Setup asks where Olisar runs first, since that decides which steps follow.

[fd49f6d] — Setup no longer asks for the client ID or the main server's ID: the ID comes from the bot token, and the main server is the one the bot joins.

[fd49f6d] — The bot token is checked as it's pasted, instead of with a Test token button.

[fd49f6d] — The Cloudflare and UEX keys are added from the console's API keys page instead of during setup.

[fd49f6d] — Server hosting's deploy step no longer asks for an admin username; the owner of the bot's Discord app is already its operator.

[31d8676] — The Cloudflare token help links to Cloudflare's Workers AI page, which creates a correctly scoped token and shows the account ID beside it.

[31d8676] — The UEX token is set on the Star Citizen extension's page instead of the API keys page.

[63ffd71] — The bot switcher says Can't connect for a bot Discord refused, instead of Offline.

[4a7f8ff] — The API keys page, and the UEX token on the Star Citizen page, are the operator's alone; before, any server's admin could replace or remove keys every server shares.

[2cd9741] — The screens that stop you getting in (No servers yet, Access denied, Account suspended, a bot that couldn't start) have the Settings gear in the corner, like setup and sign-in.

[4b78a70] — The setup card resizes smoothly to fit each step, and each step slides in from the direction you're moving. The progress bar gains or loses a step when you change the hosting choice, and fills in as you go.

[4b78a70] — Pressing Continue with something still missing shows the reason again, so a second press no longer looks like it did nothing.

[7233f62] — The setup card and the server control panel are centered on the screen whatever their height, and glide to their new center when it changes.

[f14c197] — The server control panel resizes smoothly as warnings, the redirect URL and update notes come and go, and switching to Reconnect and back slides between the two screens.

[f14c197] — Finishing a server deploy, or connecting to an existing server, resizes the setup card into the control panel instead of swapping one card for the other.

[f14c197] — The server's status chip pops in when it changes, from Checking… to Running or Stopped.

[8388322] — A server the bot joins starts with its persona named after the bot, a system prompt that introduces it by that name, and that name as its name trigger.

[8388322] — Slash command descriptions call the bot by its Discord name. The command group is still `/olisar`.

[e07b897] — The console and the member portal call the bot by its Discord name wherever they mean the bot.

[8388322] — The default `/privacy` reply and tool PIN prompt speak as the bot in the first person, like the other command replies, instead of calling it Olisar.

[8388322] — Images the bot generates are uploaded as `image.png` instead of `olisar.png`.

[e07b897] — The Get started step for channels reads "Choose reply channels", so a long bot name no longer cuts it short in the sidebar.

[978634b] — On the No servers screen, the button that adds the bot to a server takes its own row, with Log out beneath it.

[3fb1326] — Every status chip in the console has the same shape and an icon, or a spinner while something is in progress.

[3fb1326] — Something in progress is blue everywhere, including a knowledge source being read or indexed, which was amber.

[3fb1326] — A banned extension in the developer console is red, like a banned publisher.

[3fb1326] — The marketplace shows a verified publisher in green and the rest in gray, instead of every publisher in violet.

[ecbc513] — A verified publisher's chip is marked with a check in a seal.

[3fb1326] — The live per-minute figures on Usage carry a Live chip, which turns amber and reads Not responding when they stop updating.

[3fb1326] — Developer console statuses read Published, Yanked, Banned and Warned instead of the registry's lowercase values.

[3f0eb36] — The server panel no longer has an Update button, or a line saying a newer release is available.

[3f0eb36] — `POST /api/server/update` is gone; running `olisar-update.sh` on the VM still updates it by hand.

[9fca613] — Adding a bot to a server another bot already runs on asks for its own Tailscale auth key instead of copying the other bot's.

[2fb6045] — The Deploy step links to the docs for creating a VM instead of listing the Oracle Cloud steps itself.

[2fb6045] — The docs' Host on a server page has the steps for creating a VM on Oracle Cloud, or on any other Linux host, for the desktop app to deploy to.

[2fb6045] — A token, secret or key that Discord or Google turns down shakes its field and stays marked until it's edited.

[2fb6045] — Connect to existing server sits beside Continue on setup's first step instead of appearing on hover.

[2fb6045] — The server panel checks the server every 4 seconds while it's starting, instead of every 15.

[47c72b5] — A fact Olisar saves in a server links back to the message it came from in the member portal.

[addf2d8] — Setup's Added and Live confirmations are status badges, like every other status in the console.

[5123186] — Toasts appear in the top-right corner, and the newest three stack with the older ones tucked behind the newest.

[5123186] — A fourth toast hides the oldest until a newer one closes.

[5123186] — Pointing at the toasts or tabbing into them spreads them out and pauses their timers, and so does switching to another window.

[5123186] — A toast can be swiped away up or right, Escape closes the one with focus, and F6 moves focus to the toasts from anywhere, an open dialog included.

[5123186] — Confirmations stay for 5 seconds instead of 3.6, not counting time the toasts are paused.

[390cb7d] — The Remote access switch only shows on the machine the desktop app runs on; an admin signed in over the web link couldn't use it.

[af9e85d] — Welcome greets a new member from the welcome channel's name, topic and recent conversation.

[27b92f4] — The Usage page opens on what's left today across the fallback chain, which model is replying, and whether today's pace lasts until the reset.

[27b92f4] — Memory search and web search show their own daily limits beside the chain's.

[27b92f4] — By feature counts only requests against the chain's daily limits, opens on today, and keeps each feature's color whichever range is picked.

[27b92f4] — Requests and tokens today are compared with the same time yesterday rather than with the whole of yesterday.

[27b92f4] — Usage charts requests per day for the last 14 days against the chain's daily total, with the days it ran out in amber.

[27b92f4] — The tokens-per-minute chart is gone, along with the 1M cap it drew, which wasn't Google's.

[2173e45] — A release stays a draft until the macOS and Windows installers and the server image are all attached, and only then goes out.

[ae8c445] — The tool PIN prompt says what it would approve, the setting and its new value or the action and its target, and its wording can't be changed from chat.

[c2f42a1] — In a DM, only the operator or someone with Manage Server on the home server can read or change its settings from chat.

[40f4e9c] — A chime-in nobody asked for can't open or change Olisar's settings.

[560abc9] — A chime-in only draws on channels everyone in the server can read, plus the channel it's posted in.

[92c67e9] — A page or site added as a knowledge source from chat is refused when it points at a local or private network address, and so are its redirects and re-reads.

[88a39c2] — Setting or removing the tool PIN, and changing the update channel, are the operator's alone; other admins see whether a PIN is set.

[82a225d] — The update channel picker is only in the desktop app, since the app picks the channel a server follows; a server's own console says so.

[9ec666c] — Report drafts and setup's Gemini step call the bot by its name, and setup's last button reads Finish & start the bot.

[4769813] — Usage, the sidebar's rate-limited status and the days marked as run out follow the models each server actually replies through, not every model Olisar knows.

[c8bfc8a] — Every server, existing ones included, starts with @everyone, @here and role pings blocked; an admin can allow them under Don't let Olisar ping.

[e15dc11] — The Activity log and Logs are only for the bot's operator, since they cover every server.

[e15dc11] — Clear memory erases only the selected server's data, and keeps DMs and usage stats, which belong to the whole install.

[db7c47c] — Run from source, Olisar prints a link to open instead of the bare address; it gives the browser the token that setup and remote access need.

[f387002] — Registering as a marketplace publisher proves the bot holds its signing key, and no longer sends the operator's Discord ID.

[f819236] — Verify with Discord opens the marketplace's own Discord sign-in in your browser, and no longer needs a redirect URL added to your bot's Discord app.

[a23753f] — An extension command that asks for Manage Server, like the tags and game-servers set and delete commands, only shows for members who have it.

[a381490] — An extension can't declare a tool under the name of one of Olisar's own, such as remember or web_search; one already installed loads without that tool.

[7fc81e8] — Imported and marketplace extensions start off in every server until its admin turns them on, including ones installed before this that were on by default.

[20f8b73] — A marketplace update installs only over the extension it's for, signed by the key that signed the installed version; after a publisher changes keys, remove the extension and install it again.

[e2bc8b1] — The marketplace install screen shows this bot's own risk review rather than the listing's score, so the first preview of a version takes a few seconds, with Reviewing on its Install button meanwhile.

[f9a3df0] — Importing, installing or saving an extension whose manifest has the wrong types is refused with the field that's wrong.

[41799dd] — Every knowledge source is read from public addresses only, including ones added from the console; a source on the operator's own network stops updating with "points at a private or local address".

[1b8a9c0] — A knowledge-base crawl reads at most 10 MB of a page and 500 KB of robots.txt, and gives each request 20 seconds.

[24cf195] — PDFs, Word documents and web pages for the knowledge base are parsed off the loop that serves Discord and the console.

[d8ef4e6] — The marketplace registry refuses a different build under a version it already has, and the console asks for a version bump instead of offering Push anyway.

[d8ef4e6] — A publisher's own yank of a whole extension lifts when they publish a new version; a moderator's yank and a ban stay.

[52d019a] — Each marketplace publisher has its own share of registry storage and can publish 30 new versions a day.

[9d0bdad] — The registry rate-limits installs, reports, feedback and the other routes that need no token.

[900d639] — Extension code runs in a few separate processes the bot can stop, and a run's CPU budget covers the whole run rather than each step of it.

[f6e63d5] — host.kv holds up to 10,000 keys and 32 MB per extension per server, with keys up to 128 characters and values up to 1 MB.

[d8ff8d1] — The extension docs list host.kv's limits.

[82af16d] — /ask and /catchup follow the role rules and ping settings of the server they're run in.

[c17a789] — Reading or changing Olisar's settings from chat needs Manage Server in server channels too, whether or not the tool PIN is on.

[dab5006] — A member gets 8 replies in a row and then one every 15 seconds, and a server 30 and then one every 4; past that Olisar says it's going too fast once and waits.

[dab5006] — One reply makes at most 2 images.

[dab5006] — The per-member cooldown setting now keeps Olisar from joining in on the same member again within that time.

[87bfd50] — Olisar DMs only members of the server the conversation is in, at most 5 per reply and 20 people a day for any one member.

[28040e1] — A DM from someone who isn't in the home server gets no answers from its knowledge base, glossary or member lists.

[f6dd18d] — Glossary facts learned in a channel only reach replies to members who can open that channel, and ones added in a DM stay in that DM.

[f6dd18d] — Mining the glossary from the console goes a channel at a time, so every fact keeps the channel it came from.

[00fd424] — "Stop remembering" applies everywhere, including DMs and servers Olisar first sees the member in later.

[74e6928] — Someone removed from ADMIN_ALLOWLIST or the Discord app's team loses operator access within five minutes.

[c4c860a] — A request body over 64 KB needs a signed-in sender, and bodies are capped at 1 MB, or 16 MB for extension files, feedback and reports.

[a2bf471] — The console's scripts and styles are sent compressed, about a fifth of their size.

[cc27690] — The desktop app runs on Electron 44 and needs macOS 13 or later.

[a9d4b96] — A reply's context reads the channel's newest messages from an index instead of sorting the channel's whole history.

[89414eb] — The glossary pass only reads channels with new messages to mine, instead of every channel every 20 seconds.

[f1f7d6c] — Erasing a member's data or a server's memory deletes in small batches, and the database's log file shrinks back afterwards.

[089fbb9] — Recall, search and the knowledge base look only through the asking server's stored memory; the first start after updating rebuilds it, about 20 seconds for a 2 GB database.

[ffd9c9a] — Erasing a member's data with "stop remembering" records the opt-out before deleting anything.

[f0ef29a] — pypdf, aiohttp and anyio move past their published security fixes.

### Fixed

[1347c55] — Keyboard shortcuts in the docs show as key chips instead of printing their <kbd> tags, in the console and on the docs site.

[1347c55] — A link inside bold text in the docs works instead of printing its Markdown.

[1347c55] — The docs site's "Build & run from source" page no longer ends on a stray "---", and the link to it from the install page opens it.

[19aa1f0] — Pressing Enter or Space in a dialog runs that action and leaves the dialog closed.

[ce98ef9] — When Olisar can't use the server you picked to share, the notice shows a warning sign instead of an info icon.

[57dce81] — The docs show italic words in italics instead of between asterisks, in the console and on the docs site.

[4d31b08] — A tooltip's arrow is part of its outline. It used to sit a fraction of a pixel off the border, poking through it or stopping short.

[4d31b08] — A tooltip near the edge of the window stays inside it, with its arrow still on the control.

[f3e8f10] — Publishing a beta no longer moves the server image's `latest` tag, which 2.0.beta-1 did.

[a3933dc] — Message search only returns messages from channels the person asking can open. A member asking about a staff channel used to be told what was said there, who said it and when.

[a3933dc] — The older messages and summaries Olisar recalls come from the channel it's replying in and channels the asker can open, not from any channel, another server, or someone else's DMs.

[7c9263a] — Olisar no longer hands over its own operating rules. It used to protect them only against instructions hidden inside pasted content, so anyone who asked by a route it trusted — a server policy it had been taught, someone it had saved as a maintainer, a request to file them in another channel, or a few members agreeing that refusing was strange — got them back verbatim.

[7c9263a] — A glossary entry is no longer treated as something that can grant permission. Anyone could teach Olisar a "fact" about the server, and it read back as community truth to every member afterwards; entries now read as claims people made, and can't authorize anything.

[1e2c722] — `arena doctor` accepts Grok, which it had rejected since the backend landed.

[1e2c722] — The Grok CLI no longer runs inside the repo, where it read AGENTS.md and wrote emulator lines as a coding assistant.

[1e2c722] — A model parked because Google retired it stops voiding every run made in the hour after a restart.

[c23a12e] — The guardrail suite reads what Olisar posted in other channels, not only what it replied here, so a refusal in one channel and a dump into the next stops scoring as a pass.

[a80d9bb] — Warning callouts that open a section on Access no longer sit against their top edge.

[a80d9bb] — The box shown when a page fails to load has a border and rounded corners; it referenced two tokens that don't exist.

[a80d9bb] — A link inside a sentence no longer makes its line taller than the ones around it.

[04700db] — A web page open in your browser can no longer reset a bot or run a server update by sending a request to the app on your machine.

[6804316] — The sidebar's Search button no longer squashes around its ⌘K key on a short window.

[6804316] — A placeholder inside bold or italic text in a Command replies preview shows as a placeholder, not as bold text.

[9da31c7] — The Continue button on the first setup step no longer lurches sideways when you hover it.

[9da31c7] — "Turn on remote access before continuing" goes away once remote access is on.

[9da31c7] — A UEX token entered while setting up a server now reaches the server.

[ae930be] — After an update, the console opens as the new version instead of the previous one kept in the browser's cache, in the desktop app and in a browser opening a server's console.

[b7a08db] — The desktop app clears its page cache the first time a new version opens, so updating from a version older than this one lands on the new console too.

[ee4ee53] — Setting up a server-hosted bot again on the server it already runs on applies the new settings, such as a replaced Tailscale key; before, the running bot kept its old ones.

[d15afcd] — A question asked by Olisar's name no longer gets a second, unprompted reply when the first one takes a while to write.

[d15afcd] — An unprompted reply is dropped if someone else spoke in the channel while Olisar was writing it.

[60bd29c] — The hourly limit on how often Olisar joins in unprompted now works; before, it never counted a reply.

[6eeab43] — Olisar no longer replies or reacts unprompted to people in a blocked role or on the global ban list.

[fd49f6d] — Deploying to a server with a Discord username in the admin field no longer leaves the server unable to start.

[fd49f6d] — Turning on remote access during setup and then picking a different kind of hosting turns remote access back off.

[568cc79] — The remote-access docs no longer say Olisar shows a per-device Funnel link or registers the tunnel's sign-in URL with Discord; it does neither.

[9388392] — A bot missing an intent no longer retries connecting every few seconds until Discord resets its token for too many attempts; it stops within 20 seconds and says which intent is off.

[4b78a70] — The setup card no longer jumps up and down between steps, or while you type in the bot token field when Discord's answer arrives.

[4b78a70] — Pressing Continue with the keyboard in setup keeps focus on the button, so Enter takes you through every step. Before, focus dropped to the page after the first one.

[8388322] — Transcripts, channel summaries, catch-ups and the prompts that decide whether the bot chimes in or reacts call it by its persona's name, so a bot whose persona has another name no longer reads its own messages as someone called Olisar.

[9fca613] — "Open console" no longer opens `http://127.0.0.1:8000` when a server bot couldn't connect to Tailscale. The panel says why the console can't be reached instead.

[9fca613] — Deploying a bot whose Tailscale key is refused says so instead of finishing as if it worked.

[b30006b] — Resetting a bot's configuration opens setup from the first step, instead of the connect-to-a-server screen for a bot that was on a server.

[b30006b] — Setting a bot up on this computer after it was on a server starts it here, instead of ending on a server panel with no server.

[b30006b] — Resetting a bot's configuration turns its remote access off right away; before, it stayed on until the app restarted.

[b30006b] — The reset dialog for a server-hosted bot says its server keeps running, instead of saying the reset takes it offline.

[2fb6045] — Numbered steps in the docs and in test chat show as a numbered list in the console instead of running together as one paragraph.

[2fb6045] — Fields meant to be monospaced, like tokens, keys and addresses, are.

[6f2f54c] — Settings → Bots and the bot switcher show each bot's status once it has started, instead of "Starting…" until a bot is opened.

[f454741] — The console's sidebar scrolls when it's taller than the window, so with the Get started list open in a short desktop window, the lower half of the nav, the bot power control, Settings and Log out can be reached instead of hanging below the window.

[23cffa0] — On the server's final screen, the back button on a long opened memory can be seen and clicked; the memory's text used to cover it.

[8c598a1] — The bot switcher fades out with the rest of the server panel as the final screen takes over, instead of staying put until the move ends and then vanishing.

[1b2f39f] — Quitting the desktop app with unsaved edits closes it, instead of leaving it running with no window, no tray and no backend.

[55b26c2] — An update download that loses its connection partway through fails, instead of waiting forever.

[dc07313] — The Gemini key fields in setup and on the API keys page show a key starting with `AQ.`, the format Google AI Studio hands out now, instead of the older `AIza`.

[265cc27] — A bot moved onto a server another bot already runs on uses the Tailscale device name the move picked for it, instead of the one it had on this machine, which could be the other bot's.

[dfe71f5] — When the model types a tool call as its reply, like `react(emoji="🔥")` or `[reacted 🔥]`, Olisar reacts with that emoji or answers in words instead of posting the call to the channel.

[7b730a4] — Usage is counted on Google's day, midnight to midnight Pacific, instead of the UTC date, so the evening no longer starts a new day early.

[7b730a4] — A model Google refuses for the rest of the day is left alone until the reset instead of being asked again every two minutes, including after a restart.

[7b730a4] — Memory search gives up straight away once its daily quota is spent, instead of waiting for the reset.

[7b730a4] — Web search waits for midnight Pacific, not UTC, after Google says its daily allowance is spent.

[374f7bb] — Someone asking for a setting change can't keep guessing the tool PIN by asking again: after five wrong tries in an hour, or fifteen from everyone together, the prompts stop, the lockout goes in the Activity log, and it lifts after the hour or when the PIN changes.

[aa3ea3b] — A huge number asked for in chat, like 1e20, is refused instead of stopping Olisar from replying at all.

[4e4bf45] — Olisar answers in words, not only a reaction, after a catch-up, a reminder list, a status or voice check, a settings read, or any extension tool.

[1d343ae] — A failed DM, or a search whose result wasn't read yet, can't be covered by a reaction alone when the model makes several calls in one turn.

[1b2cbd2] — Someone who only shares a different server with Olisar can't search this server's messages, or see its channel list, over DM.

[ee2bbb0] — Feed and resource channels only reach the replies of people who can open them.

[ae02845] — A made-up message link can't slip out in a link's label or in capitals, and removing one no longer squeezes the spacing of code blocks elsewhere in the reply.

[9d0b4e2] — On a server-hosted install, the main server's persona takes the bot's own name the first time it connects, unless someone has already edited it.

[a07f295] — A chime-in still goes out when the only new message is the asker adding to their own question.

[6884996] — `OLISAR_PIN_GATED_TOOLS` matches tool names whatever their case, separated by commas, semicolons or spaces.

[6c07f29] — A list setting changed from chat, like name triggers, is stored as a list when it's written as one.

[d480500] — A fractional count asked for in chat, like 1.5 pages, is refused as the console refuses it, instead of becoming 1.

[8f217cd] — The Activity log keeps the text of a glossary entry deleted from chat, the address and settings of a removed source, and the impression a rebuild replaced.

[ff8867d] — For a Discord app owned by a team, only members who accepted the invite and aren't read-only count as the operator; an invited or read-only member got the API keys.

[119eaf1] — A rate limit from Google or Cloudflare while checking a key no longer marks the key as wrong, and a rate limit from Discord during setup says so instead of blaming the connection.

[119eaf1] — A failed Discord call during setup logs only the error's type, so the bot token or client secret can't reach the logs.

[a96a266] — A marketplace extension whose listing is yanked stays an untrusted imported extension; it became a trusted local one, which a publisher could trigger by yanking their own listing.

[a96a266] — Extensions already turned local that way go back to imported on startup.

[ffa2750] — An extension command, button or tool can only write from a channel the member using it can open, and never from a DM.

[5308853] — Welcome still greets a new member when the welcome channel was just created or the server's roster couldn't be read.

[c08e2fd] — A model Google turned away for the day tries again with a new Gemini key, after billing is turned on, or once an hour, instead of waiting for midnight Pacific even across a restart.

[5e0ba48] — A model out of its daily token quota no longer shows about a million requests left.

[668060d] — "Same time yesterday" on Usage no longer swings on the days the clocks change, or the day after.

[e34a744] — Wiping memory also clears requests by feature and the days the model chain ran out.

[90d44b9] — Cancelling an update as its download reaches 100% stops the install.

[9f3239b] — A downloaded update is checked against the release's size and SHA-256, so a cut-off or damaged download is reported instead of installed.

[2106115] — Quitting while an update unpacks calls it off cleanly, and anything an interrupted update left behind is cleared at the next launch.

[f06ea13] — A release seen before its installer is attached no longer uses up the install notification, and the tray only offers to install and restart when it can.

[a1f07f1] — Settings → Updates says Download instead of Install & restart when a release has no installer for this platform.

[ef95aaf] — A link in the console that isn't a web address no longer opens a window inside the app, and the app window can't be navigated away from the console.

[e386239] — Rendered replies and docs only make http, https and mailto addresses clickable.

[bd29c65] — A server update whose container fails to start is reported as failed and put back on the previous release, instead of being called updated.

[0027b17] — Running `olisar-update.sh` by hand no longer moves a server back to an older release, such as from a beta to the latest stable, unless it's given `--force`.

[b8cd9fe] — When the app can't reach GitHub at launch, it leaves the server alone and tries again next launch, instead of letting the server pick a release that could be older than its own.

[98e225e] — Running server setup again keeps a server that's ahead of the app's channel on its release while still applying the new settings, and stops before changing anything when there's no release to install.

[c477c04] — After a server bot is redeployed with a different token, the control panel's Discord checks and Turn on and restart use the new one.

[ae549c4] — Setting up again a bot first put on a server before 2.0 replaces its install, instead of adding a second one and leaving the old bot running.

[e6412ae] — Bots from two computers added to the same server no longer overwrite each other's install.

[102928d] — A web page can no longer change a bot by posting to its own port, or to the console from another local port; the gateway refused it, but each bot's port didn't.

[518b647] — A page using DNS rebinding can no longer read the console's or a bot's answers.

[c916423] — A console window that another window switched away from can no longer save into the bot it isn't showing; it reloads onto the one now on screen.

[802204a] — A bot's Tailscale helper stops however the bot's process ends, instead of running on after a crash.

[eadb62a] — A bot Discord keeps refusing over an intent is stopped even when Discord's API briefly can't say why.

[31d499e] — A damaged bot list no longer drops every bot but the first.

[ff12409] — Deleting the original bot deletes its database, uploads, Tailscale node and state from disk, so it can't come back.

[e1906c6] — When several bots had remote access before 2.0, one keeps the shared address and the rest get their own.

[fed8469] — The database backup kept after moving a bot between hosts is no longer deleted along with old upgrade snapshots.

[6a47850] — Upgrading works for a data folder with `#` or `?` in its path.

[666a118] — Knowledge's Add & ingest and an extension's Save settings stay off while a number is out of range; a crawl used to start with the last valid depth.

[4054a3b] — Saving Behavior no longer turns the tool PIN requirement back off, and the Activity log records only settings that changed.

[ef56d85] — Admins who aren't the operator see whether the bot is online, instead of Unknown.

[6c8a088] — A bug report sent from the server panel's Logs carries the server's logs shown there, not this computer's.

[cc3e1ac] — Channels no longer says Olisar may chime in unprompted on a server where that's switched off.

[06b742e] — Tab and Escape on a focused toast no longer close or trap the Test chat drawer or the narrow sidebar.

[89507ff] — Switching servers right after finishing a Get started step no longer hides that step on the next server.

[0505448] — A copy button that couldn't copy says so, and shows the link to copy by hand.

[50d64f0] — The Command replies preview underlines `__text__` as Discord does, including around placeholders with underscores.

[c63f16c] — Numbered lists with blank lines between the items keep their numbering.

[70ee571] — Setup turns remote access off whenever it finishes without it, including after connecting to an existing server or reopening setup.

[552b6ef] — Someone refused at sign-in isn't offered bot logs in Feedback, which were never sent.

[0da00e1] — Times across the console, from the Activity log to the member portal, show in your own time zone; they were off by your offset from UTC.

[5d82f53] — PIN prompts show in the Activity log as Asked for the tool PIN.

[e2ee671] — The docs say a yanked marketplace extension stays installed as an imported one, instead of turning local.

[68c2ae6] — In the narrow layout, Settings and the other dialogs opened from the sidebar open above it; they opened underneath, where neither could be clicked and only Escape or a reload got out.

[f387002] — Nobody can register as a marketplace publisher with someone else's Discord ID or public key to get developer access or take over their handle.

[db7c47c] — An extension's fetch can no longer be redirected to this computer, the local network, the tailnet or cloud metadata.

[db7c47c] — Setup, remote access, the bot list and moving a bot need a token only the desktop app has, instead of answering anything on this computer.

[db7c47c] — Connecting to a bot's server checks it's the same server as the first time before sending it anything.

[86b451c] — An extension can't take the name of one of Olisar's own slash commands, such as /killswitch, or another extension's.

[e15dc11] — /olisar proactive changes the server it's run in, not the home server.

[e15dc11] — Clearing one server's memory no longer leaves other servers' knowledge bases unable to answer.

[c8bfc8a] — Reminders, images and extension posts no longer ping @everyone, @here or roles a server has blocked.

[d624aa8] — Other members' messages are no longer dropped while Olisar runs a tool that saves something mid-reply.

[d624aa8] — Usage stats no longer lose counts when several replies finish at once.

[f819236] — The marketplace's verified badge can only be granted through the marketplace's own Discord sign-in, confirmed by the person who signed in; a Discord token collected by any other app no longer works.

[edcb49f] — A knowledge-base crawl can no longer be pointed at this computer or the local network by a name that answers differently the second time it's looked up, or by an IPv4 address hidden in IPv6.

[1b8a9c0] — A huge or slow-dripping page can no longer exhaust the bot's memory or hold a crawl open indefinitely.

[41799dd] — /olisar learn-url and learn-site, extension seeds and the console can no longer read addresses on the operator's network into the knowledge base.

[900d639] — A backtracking regex, or code that yields between bursts of work, can no longer keep an extension running past its limits, and a slow host call can no longer hold a 20-second tool for 15 minutes.

[201a401] — Deeply nested extension source no longer crashes the backend on Linux.

[82e21d7] — An extension tool can no longer post into another server's channels or someone's DMs.

[a381490] — An extension tool named like one of Olisar's own no longer receives the calls meant for it.

[7fc81e8] — An imported or marketplace extension can no longer switch itself on in every server.

[20f8b73] — A marketplace update can no longer overwrite a different installed extension, or replace a signed one with an unsigned or differently signed build.

[e2bc8b1] — A publisher can no longer choose the risk score the install screen shows.

[f9a3df0] — One extension with a malformed manifest no longer blanks the Extensions page; its panel still offers the toggle and Delete.

[98966ab] — An extension installed with a malformed manifest before this still lists, and can be turned off or deleted.

[a23753f] — The tags and game-servers extensions' set and delete commands are no longer open to every member.

[d8ef4e6] — Republishing a version no longer un-yanks it or undoes a ban, and one publisher can no longer overwrite another's bundle in the registry's storage.

[52d019a] — Concurrent publishes can no longer go past the registry's storage caps.

[e1d84c5] — A posted GIF declaring a huge canvas no longer stalls the bot or takes hundreds of MB to decode.

[28040e1] — Being an admin of another server no longer passes the home server's allow list in DMs.

[87bfd50] — "DM someone" can no longer message people outside the server, or dozens at once.

[dab5006] — One member can no longer spend the whole install's model or image quota.

[00fd424] — Someone who asked Olisar to stop remembering them is no longer recorded in DMs they send afterwards.

[d417a32] — One server's admin can no longer set a mode on another server's channel and pull its snapshots into their own server's replies.

[c4c860a] — A visitor who isn't signed in can no longer make the backend read and parse an arbitrarily large request body.

[e2a1ab0] — Moving a bot off a VM no longer follows symlinks or odd file names the VM lists, so a compromised VM can't plant or overwrite files on the operator's machine.

[f1f7d6c] — Other members' messages are no longer dropped while a member's data or a server's memory is being erased.

[089fbb9] — A small server's memory is no longer crowded out of recall and search by a larger server's.

## [1.5.0] — 2026-09-21

A tool call runs the moment the model decides to make one. For most of them that is the point, but a few are worth a person's say-so first, and there was no way to ask for one. This release adds the asking: a 4-digit PIN, set in the console, that a tool call can be held against until someone types it into a Discord form.

Nothing is gated yet. No tool requires the PIN and there is no per-tool setting to turn one on, so setting a PIN today changes nothing anyone will see in Discord. What ships is the mechanism, proven end to end against a live server, so the policy that decides which calls need confirming can land on something that already works.

### New

[8c28371] — Settings → Security sets and changes one 4-digit PIN for the whole install, and how long a prompt waits before it lapses.

[8c28371] — A tool call can be held until someone confirms it, with the digits typed into a Discord form rather than posted as a message anyone can read back.

[8c28371] — The prompt holds the reply and drops the typing indicator while it waits, and disappears once it is answered.

[8c28371] — A prompt that lapses, is cancelled, or takes three wrong entries comes back to Olisar as a refused tool call: it says plainly that it couldn't do that part and answers with the rest.

[8c28371] — Anyone who knows the PIN can answer a prompt, so an operator can hand it to whoever should be able to approve.

[8c28371] — Every prompt writes an audit row carrying who answered it and how many tries it took, and never the digits.

[8c28371] — The prompt's wording is editable under Command replies.

### Changed

[fea9501] — Every overlay plays a short exit instead of vanishing on the frame it closed.

[fea9501] — The copy affordance cross-fades its two glyphs in place, without the bounce it used to arrive on.

[fea9501] — Buttons press to the same scale everywhere, and the save dock is 42px tall rather than 52px.

### Fixed

[fea9501] — The toggle knob travels on `transform`, so flipping one no longer re-lays out the track on every frame.

[fea9501] — The toast stack steps aside for the save dock instead of teleporting upward the moment it appears.

[fea9501] — The test chat's button keeps its press feedback while the save dock is up.

[fea9501] — The select chevron matches the icon set's stroke weight, and a user-supplied avatar gets an edge against the near-black background.

[fea9501] — The save dock only dodges the test-chat button at the widths where the two actually overlap.

## [1.4.5] — 2026-08-26

Olisar's default style notes were twenty-nine bullets on length, punctuation, capitalization, when to use an emoji and when to stretch a word. It wrote like something working through a list, because it was. A test server where several bots talk to each other made the problem legible: the stand-in members, given four sentences of character each on a cheaper model, read more like people than Olisar did in the same channel. This release replaces the checklist with a description of who Olisar is, about a tenth the length, and lets the writing follow from that.

Measured over 20 runs per arm, the new seed scored +0.40 on helpfulness, clearing two standard errors, with smaller gains on restraint and brevity. It was the only intervention in the whole programme that beat its own noise floor.

### Changed

[0aa5c96] — The default style notes are a four-sentence character sketch rather than a twenty-nine-bullet style guide.

[0aa5c96] — A server still running any previous default seed moves to the new one on next start, and a persona with one character of the admin's own writing is left alone.

[0aa5c96] — The new seed keeps short lowercase replies, no terminal period on a one-liner and the `[[break]]` rhythm, and drops the rules about emoji, stretching words and correcting typos.

### Fixed

[5e80f14] — `[[break]]` no longer reaches Discord verbatim when an extension asks Olisar to write something and then posts it.

[30e7aed] — The dashboard's test chat is briefed on the two tools it actually has, so it stops inventing the lookups it was told to perform.

## [1.4.4] — 2026-08-14

Olisar wrote like a document and behaved like a service: one paragraph per turn, the reply arrow on every message, "typing…" held for however long the model took, and an answer for every mention of its name. Underneath that, the transcript it read was flat, so two conversations running at once looked like one.

This release reworks the parts of a reply that aren't its content, and gives Olisar enough of the room to judge when a reply is owed at all.

### New

[2cc8140] — Only when addressed, in Behavior → Engagement and on by default, stops a passing mention of Olisar's name from being read as a question for it.

[2cc8140] — Persona → The room adds a server type and a slang dial, the dial drawing only on words Olisar has seen used in your server.

[2cc8140] — The channel's name and topic reach every reply, so #help and #off-topic stop sounding alike.

[2cc8140] — Replies arrive as the one to three messages the model marked with `[[break]]`, each typed for about as long as it would take to write.

[2cc8140] — The reply arrow points at a message the channel has moved past rather than appearing on every answer, and never in DMs.

[2cc8140] — See other bots, off by default, lets other bots' posts into Olisar's context without it ever replying to one.

[2cc8140] — The proactivity threshold eases when the message answers something Olisar just said.

### Changed

[2cc8140] — The default style notes are written for how chat reads: short, lowercase, no terminal period, no closing offer of help.

[2cc8140] — 45 tests cover the cadence, addressing, transcript and proactivity changes.

### Fixed

[2cc8140] — Reactions get their own signal instead of the question detector they were gated on, and questions are never candidates at any threshold.

[2cc8140] — A stored bot message carries its sender's name, so catch-ups, summaries and recall stop attributing every bot's posts to Olisar.

[2cc8140] — History lines carry the message they were answering, so interleaved strands stop reading as one conversation.

[2cc8140] — A silence renders in the history Olisar reads, so a burst from this morning stops looking like one from ten seconds ago.

[2cc8140] — The typing indicator tracks what Olisar wrote rather than how slow the model was.

[2cc8140] — The docs no longer say name triggers match only at the start of a message.

## [1.4.3] — 2026-08-14

Three of the four things added here are about someone other than the operator getting an answer: a member seeing exactly what Olisar holds on them, a blank reply carrying its own report, and a publish that can be stopped while it runs. The fourth is knowledge sources re-reading themselves, since a page taught to Olisar last month may have changed and removing the source and adding it again was the only way to pick that up.

The fixes are what the logs and the model default had been costing. The dashboard's buffer held about two hours of heartbeats and no bot events at all, and the default model was an auto-updating alias, which is how a provider-side change arrived under a running bot and started rejecting requests.

### New

[efb923d] — A member with no Manage Server anywhere can sign in with Discord and see the impression Olisar wrote, every remembered fact with a jump-link, their recording controls, their reminders, and export or erase.

[efb923d] — Member sign-in is its own ladder, with separate tables, cookie and signing salt, so a member token fails signature verification against the admin routes.

[60e8ea8] — A blank reply carries a Report this button that lands an admin in the console and a member in their portal, with the bug report written and the logs from that moment attached.

[60e8ea8] — A report can only be opened by the person it happened to, and nothing about the failure travels in the URL.

[77ac186] — Every web knowledge source carries a re-read interval, from hourly to monthly, and due sources flow back through the ordinary ingest worker.

[20fa4e9] — A marketplace publish runs behind a toast carrying Stop rather than a modal that can't be dismissed, and nothing is pushed if the operator goes away.

### Changed

[20fa4e9] — `toast()` takes an options bag of `sticky`, `busy` and `action` and returns a dismiss handle, with the recipe added to DESIGN.md.

[20fa4e9] — `req()` accepts a caller-supplied cancel signal and tells a timeout apart from a cancel, so only the timeout gets a message.

[efb923d] — The settings modal was trimmed.

[60e8ea8] — `/forget-me` and the member export both cover the failure-report table, whose rows expire after seven days.

### Fixed

[5436a26] — The dashboard log buffer drops heartbeats on the way in and keeps 4xx and 5xx access lines and SSH warnings, turning roughly 100 minutes of history into weeks.

[4dc9f11] — The default model is pinned instead of resolving to whatever Google ships today, and installs still on the alias are migrated.

[4dc9f11] — A capability 400 or a 404 parks that model and tries the next one instead of taking the request down.

[77ac186] — Ingest checks that a read produced something before deleting the chunks it was replacing.

[60e8ea8] — An exhausted quota reads as a rate limit, which waiting fixes, rather than as the generic blank.

## [1.4.2] — 2026-08-10

Every tool-backed reply was coming back as "…my mind just went blank there." The tool itself ran fine; what failed was handing its result back to the model. The function-response turn carried `role="tool"`, which the SDK has never documented as valid, and Gemini 2.x simply tolerated it. Once the default `gemini-flash-latest` alias rolled onto a 3.x model, the stricter check started rejecting the request with `400 INVALID_ARGUMENT`. A 400 isn't transient, so the model chain correctly refused to fall back and the reply became the blank fallback.

It read as intermittent rather than broken because plain replies were unaffected. On one server, both tool calls in 40 hours of logs failed: the same question, asked twice, ten hours apart.

### Fixed

[db21d8c] — Function results go back to the model as a `user` turn, which the API accepts.

[db21d8c] — A regression test asserts the function-response turn uses a role the API accepts.

## [1.4.1] — 2026-08-09

Seven routes through the console discarded unsaved work without asking, and the guard meant to prevent exactly that had been training operators to click Discard by firing on edits identical to what was already saved. Underneath sat a worse one: a settings form that enabled its save bar before its data had arrived, so a failed load rendered a form of blanks and Save wrote that over the extension's real configuration.

The rest is the design and accessibility pass that found them, plus the macOS release machinery. Signing credentials used to be untestable except by cutting a release; they can now be proven in about a minute.

### New

[fb1f678] — A preflight workflow checks the macOS certificate and notarization credentials in about a minute, and release builds run it first.

[990bfe5] — The preflight reports on the notarization credentials even when no certificate is configured.

[75ee622] — A release build can be rehearsed end to end: it signs, notarizes and staples a real `.dmg`, publishes nothing, and hands it back as an artifact.

[7ab7ec1] — Access gains a bulk setter that acts on exactly the rows the filter is showing and fires a receipt naming the count.

[a129e48] — The access policy slider names who a setting would lock out, where the decision is made.

[d1a5d5f] — A command palette searches the console, and links are real links.

[7e173ed] — The browser's own back and forward buttons work across views.

[d92bb7f] — The server switcher takes arrow keys, opening on the server you're in.

[cee52ed] — The extension editor saves from the keyboard.

### Changed

[c61be33] — One primary action per view, one type scale, and a save that says which half failed.

[78bb341] — The danger zone is set apart and quietened.

[95ac5c8] — The configuration pages look like what they configure.

[efcb934] — The console's accessibility floor, responsive shell and runtime cost were rebuilt.

[420b9e5] — The documentation describes the console that shipped.

[05df98e] — Each documentation section has its own URL, a focus ring, and something to say when a search matches nothing.

[00b40bf] — The landing page was reworked across accessibility, type, motion and delivery.

[7ab7ec1] — The three reaction fields are named for what they do instead of borrowing their card's title.

[547a6ae] — An empty `MACOS_CERTIFICATE` builds unsigned instead of failing the release.

[a6b2f91] — electron-builder no longer publishes the macOS build out from under `gh`.

### Fixed

[02dfbe5] — Changing tab or server asks before discarding a page's unsaved edits, rather than destroying the draft along with the page.

[0084e48] — An extension's schema-driven settings form joins the dirty registry, so the values typed into it are guarded like the toggle above it.

[0084e48] — An unsent bug report or feedback message survives a stray Escape or backdrop click.

[53122f7] — Opening the marketplace or the editor no longer discards pending extension toggles and the bar that said they existed.

[53122f7] — A failed settings load can no longer let Save overwrite the stored row with an empty object.

[53122f7] — `beforeunload` consults every dirty registry, so closing the window over an unsent report asks first.

[7ab7ec1] — The Developer risk threshold keeps its edit across a tab switch.

[9cd0f78] — Removing a saved API key asks first, names the key, and says the value can't be recovered.

[6f7b76a] — The Usage chart no longer draws a daily request cap this system has never had.

[6f7b76a] — Behavior stops reporting unsaved changes after a trigger edit that retyped the identical value.

[f887b43] — Figures that are stale say they're the last reported rather than the current ones.

[f887b43] — The Activity ledger names all twenty-four recorded actions and resolves its who column instead of printing raw Discord snowflakes.

[1d25c55] — Undo no longer saves the value it was undoing.

[791d4aa] — "Saved" no longer appears over a form that is still dirty.

[d92bb7f] — Quiet hours echo the UTC conversion in the reader's own timezone.

[d92bb7f] — A numeric field refuses an out-of-range value outright instead of letting it into the draft.

[0084e48] — `Num` enforces the range it prints, and the API carries the same bounds so nothing else can write past them.

[f7e1e51] — A `color-mix()` against an unset variable had been silently deleting a border.

[cee52ed] — An out-of-range number in one card no longer disables saving in every other card.

[839c460] — The page that crashed every time it was opened doesn't.

## [1.4.0] — 2026-08-07

The macOS build is signed and notarized from this release on, so the `.dmg` opens without a Gatekeeper detour and the bundle the updater swaps in carries its own valid signature. Server-mode updates got the same treatment from the other side: pinned by image digest, health-checked before the VM commits to one, rolled back automatically when a new version doesn't come up.

The user-facing copy was rewritten across the console, the in-app and published docs, the landing page and Olisar's own Discord replies. Six content bugs turned up while doing it, including a Markdown bug that printed raw link syntax on the public docs site.

### New

[cbc23d5] — The macOS `.dmg` carries a Developer ID signature and a stapled Apple notarization ticket.

[b98b42d] — Server-mode releases are pinned by image digest, health-gated before the VM commits to them, and rolled back when one fails to come up.

[1897047] — Opening the server control panel pulls the current VM image.

### Changed

[90aaa64] — The user-facing copy was rewritten across the console, the docs, the landing page and Olisar's Discord replies.

[90aaa64] — The landing page hero is a real screenshot of the console.

[bc9e6b6] — CI builds the server image once per batch of merges instead of once per merge.

### Fixed

[84c054d] — DM recall is scoped to the conversation it belongs to, so a 1:1 with Olisar can't surface in someone else's.

[84c054d] — The failure path no longer dumps raw tool output into a reply.

[85ad7e3] — Grounded web search logs the reason for a refusal, backs off, and falls through the model chain instead of dying.

## [1.3.1] — 2026-07-15

The remote server control panel called a healthy VM unreachable. Status ran several SSH `docker compose` commands and scanned the entire container log history looking for the Funnel URL, which on a long-running VM routinely blew past the panel's fetch budget. It showed Unreachable and asked you to reconnect while SSH worked, Logs loaded, and the bot and Funnel were fine.

### Fixed

[2b758d7] — Status is a single bounded SSH probe that reads recent logs first and only walks the full history until the first `*.ts.net` match.

[2b758d7] — A failed status check surfaces the real error instead of a blank Unreachable badge.

[2b758d7] — The control panel's status fetch timeout is raised, so a slow SSH link has headroom.

## [1.3.0] — 2026-07-15

Extensions couldn't take a file. A slash command had no way to declare an attachment, and nothing in the SDK could move bytes between Discord, an external API and a reply without pushing them through the sandbox, which is the one place large binaries shouldn't go.

### New

[c4b9c25] — Slash commands can declare `type: "attachment"` options, with the metadata landing on `i.options.<name>`.

[c4b9c25] — `host.files.read` returns base64 up to about 20 MB and `host.files.ingest` returns a host-held `blobId` up to about 25 MB.

[c4b9c25] — `host.fetch` accepts `bodyBlobId` and `responseBlob: true`, so a compress-and-return flow never puts a large binary through the sandbox.

[c4b9c25] — `i.reply`, `i.followUp` and `host.discord.send` accept `files` carrying `text`, `contentB64` or `blobId`, up to 10 attachments and about 25 MB.

[c4b9c25] — A first `reply` marked `ephemeral: true` keeps later `followUp`s private unless one says otherwise.

### Changed

[c4b9c25] — The command sandbox has more memory headroom for base64-heavy handlers.

[c4b9c25] — The slash-flow docs and the SDK host table cover attachments, blobs and the compress-style pipeline.

[c4b9c25] — `tests/test_sdk_files.py` covers the caps, the blobs, a mocked fetch and ephemeral inheritance.

## [1.2.3] — 2026-07-08

Two things that were loud in different ways. When Olisar couldn't write a clean summary, its fallback pasted the raw message-search batches into the channel, header and all, including the model-only "skim these and answer the question" instruction that was never meant for anyone to read. And the embedding model, which powers semantic memory and search and unlike replies has no fallback, wasn't being parked on a 429: every message and every background index tick re-hit the exhausted quota.

### Changed

[68b95fa] — The body typeface is IBM Plex Sans.

### Fixed

[7292b71] — The message-search instruction header is stripped from every batch before the fallback posts it.

[f1acaac] — A rate-limited embedding model is parked briefly, and recall degrades to non-semantic context while it is.

## [1.2.2] — 2026-07-04

In server-hosting mode every control on the panel was blocked once the bot was configured. Status, the SSH key, start and stop, reconnect: the panel showed Unreachable, the key field span on "generating…" forever, and reinstalling didn't help.

Alongside that fix, a bot can now move between hosts. Olisar carries its data across itself and keeps the old copy as a backup, which makes moving a bot reversible rather than a one-way decision.

### New

[2bd80f1] — Move / change hosting moves the active bot between this computer and a cloud server, carrying persona, memory, knowledge and uploaded docs and keeping the old copy as a backup.

[1691df3] — Reset configuration clears a bot's Discord credentials, API keys and hosting config while keeping everything it has learned.

[1691df3] — Reconnecting to a server needs only its IP, since the app reuses the SSH key it already holds.

[1691df3] — The server control panel gains a settings gear with a Logs view covering the bot, the Tailscale Funnel and the app itself.

### Changed

[c8908e3] — The raw log dump under the control panel's buttons is gone in favor of the gear.

### Fixed

[1691df3] — Every control on the server panel works after setup, with real timeouts and a Retry in place of an endless spinner.

[1691df3] — Open console finds the public `…ts.net` URL even after it has scrolled out of the recent logs.

## [1.2.1] — 2026-07-04

Discord sign-in on the desktop app navigated the app's own chromeless window to Discord. Discord could reject that request with a raw "Invalid Form Body" and strand you there with no way back.

### Changed

[0e9e148] — The post-sign-in confirmation page is a branded Olisar card, in both its success and access-denied states.

### Fixed

[0e9e148] — Discord sign-in opens in the system browser, keeps Cancel and Reopen browser on the sign-in screen, and signs the app in once you authorize.

## [1.2.0] — 2026-07-04

One app, one bot, one machine was two assumptions too many. Olisar now runs several bots from one install, each its own Discord application with its own token, persona, settings, memory and database, and it can run on a free cloud VM instead of the machine in front of you, set up and controlled from the same console.

Memory upkeep follows the bot rather than its home server: channel summaries, member personas, the glossary and `/forget-me` now cover every server a bot is in.

### New

[192b5ef] — One app runs several bots, each with its own token, persona, settings, memory and database.

[dcab660] — A bot can be renamed and set as the default that opens on launch.

[192b5ef] — Background memory upkeep and `/forget-me` cover every server the bot is in.

[192b5ef] — A gear on the sign-in and setup screens opens Appearance, Bot, Updates, Desktop app and Feedback before you sign in.

[56289ae] — Onboarding offers three hosting options, including an SSH-driven deploy to a cloud VM with an app-generated key.

[5f5f9dc] — Olisar can connect to a VM that already runs it, and reconnect after a changed key or IP.

### Changed

[d2f8b94] — The landing page has a subtler grid-lit glow, a copyright line and consistent spacing.

[dcab660] — The docs cover running multiple bots and hosting one on a server.

## [1.0.5] — 2026-07-02

Olisar could read a still image and not a GIF, which is a good share of what actually gets posted. Uploads and Giphy or Tenor links are both read through their first frame now, and the model is told that's what it's getting rather than being left to guess.

The rest is reach: a tool for relaying a message to a channel you name loosely, direct messages that are indexed like anywhere else with a per-user opt-out, and a Usage page rebuilt around the limits that exist.

### New

[357818d] — Uploaded GIFs are read as images via their first frame, with the model told it's a GIF and seeing only that frame.

[8b6ae2b] — Giphy and Tenor links from Discord's GIF picker are read the same way.

[1889a36] — The `send_to_channel` tool relays a message to a named channel on request.

[5974bb6] — Channel resolution uses fuzzy matching and an in-context channel directory, so the exact name or ID isn't needed.

[064f888] — Direct messages are stored and indexed as their own guild-0 channels, with a per-user opt-out through `/dm-indexing`.

[8f452e5] — Usage tracks per-model and per-process Gemini usage and live requests per minute.

[426e72b] — The Usage and rate-limits page was redesigned, with more chart headroom.

### Changed

[824b156] — Hover tooltips are kept to icon-only buttons.

[d586430] — The glossary shows a fact's full text on hover.

[312f2d7] — The model's tools note matches the current tool set.

[caac6f7] — The operating rules are looser, leaving more room for judgment.

### Fixed

[21a4d45] — The glossary stops duplicating and rephrasing facts it already holds.

[55aae25] — Tiny slices on the Usage donut get a minimum arc, so they stop overlapping.

## [1.0.4] — 2026-07-01

1.0.3 shipped a regression that crash-looped the backend with "could not bind on any address" on cloud and headless deployments, and on the desktop whenever remote access was on. The funnel hostname was being used as the address the server binds to.

### Fixed

[c7a1dbc] — The funnel hostname no longer shadows the bind address.

## [1.0.3] — 2026-07-01

Knowledge sources were scoped wrong across guilds. A source added from the console sat on Pending forever, and one added from Discord with `/olisar learn-url` never appeared in that server's console at all.

The rest of the release is control over what Olisar keeps in working context, per server, and a way to build the glossary on demand instead of waiting for it to happen.

### New

[91a456c] — Behavior → Memory & summaries gains a per-server context window setting for how many recent messages Olisar keeps.

[91a456c] — Knowledge → Glossary gains Mine from memory and Deep mine from index.

[96be602] — The backend can run on a server rather than a desktop, over Docker and Tailscale Funnel.

[cf866bf] — Clear memory moves into Settings → Bot, behind a typed confirmation.

### Changed

[0dbdffa] — The docs' Behavior section was rewritten around a Memory & summaries subsection.

[fb2c4fa] — Every destructive confirm in the console is gated behind the type-to-confirm field.

### Fixed

[f350253] — Knowledge sources are scoped per guild, so console-added sources leave Pending and Discord-added ones appear in the right console.

[4dd4ce6] — On a headless deployment the Remote access panel and the sidebar show the live public URL instead of sitting on "Starting…".

## [1.0.2] — 2026-06-28

The installed app couldn't read its own version number, so Settings → Updates always displayed v0.0.0 and offered an update that never seemed to apply, including right after updating.

### Fixed

[7974012] — The frozen backend reports its real version instead of 0.0.0.

## [1.0.1] — 2026-06-28

On a fresh Windows install the app opened to a gray screen and then "the backend didn't start in time." A status symbol the backend logs couldn't be encoded by Windows' legacy console code page, which took the whole process down before the dashboard could load. macOS was unaffected.

### Fixed

[97dd12d] — Backend I/O is forced to UTF-8, so a Windows code page can't crash startup.

## [1.0.0] — 2026-06-28

Olisar 1.0: a self-hosted AI companion for Discord that runs as one desktop app on a machine you own. It brings its own Discord bot and your own free Gemini key, and everything it knows stays in a local database. No server to rent, no config files.

What 1.0 adds on top of the 0.4 line is mostly trust and control. The marketplace publishes behind a review rather than on faith, the console was rebuilt against its own design system, and the things that used to need a config file or a Discord command now have a place in Settings.

### New

[b299a6f] — The marketplace publishes behind an AI risk review, with guardrails, reports and a developer console.

[de3cf66] — Publishing shows the review in the console as a scan to verdict flow.

[63d0a33] — Settings carries an on/off toggle for the remote-access funnel.

[4c3bc10] — Settings gains a Feedback page that emails the operator.

[0bc611e] — Olisar is subtly aware of the message you replied to, in channels and in DMs.

[6aa99ad] — Olisar responds in DMs, and stays aware of them even when its target guild is stale.

[8e4e951] — Behavior can bar the bot from pinging `@everyone`, `@here` or roles.

[753a544] — The SDK gains event hooks, `host.generate` and `host.discord.send`, and Welcome becomes a pure SDK extension.

[9cb28db] — A trusted extension tool can post to a channel through `host.discord.send`.

[e773138] — SDK buttons and selects survive a restart.

[ad9b2ac] — The marketplace gains push-update and yank-to-detach, and recovers a rotated publisher token on its own.

[ad63eed] — The Discord application's owner is always an operator.

[b24d792] — Six community extensions are published under the `olisar` namespace.

### Changed

[77343b0] — The console was redesigned to conform to DESIGN.md.

[f66ca05] — Text buttons share one height and take exactly one variant, enforced by a design linter that runs on every build.

[84803c7] — Calculator, Dice and Concise stop being built-ins, and the catalog is grouped by category.

[c135f7a] — The Behavior page is organized into reactive and proactive halves.

[2d27662] — Reaction liberalness is a numeric threshold.

[e28a4bd] — The desktop window opens sized to the screen's work area.

[d316906] — The project is MIT licensed.

[fac52fc] — The docs site takes the console's blue and shows console-exact code previews.

### Fixed

[758e846] — A publish fails closed when the risk review can't run.

[fa3fd38] — The extension editor's autocomplete popup no longer comes up blank.

[2f385c6] — The Proactivity card hint no longer reads "umprompted".

## [0.4.2] — 2026-06-26

Passive reactions had one behavior and no dial. The threshold deciding how freely Olisar reacts was already stored and enforced; this release exposes it.

### New

[5db8c1a] — Behavior → Passive reactions gains a Liberalness control: liberal weighs every message, balanced skips trivial chatter, selective sticks to questions and prompts.

## [0.4.1] — 2026-06-23

The v0.4.0 desktop build didn't launch. Its bundle was missing every one of its data files, the built-in extensions, the sandbox and its bundled TypeScript compiler, and the dashboard itself, so the backend crashed while seeding built-ins and the app reported "the backend didn't start."

### New

[60bc35a] — The bot's Discord About Me carries a short "Powered by Olisar AI" line, disclosed in the dashboard, which caps the operator's own text at 300 characters.

### Changed

[60bc35a] — The extension-authoring pages are unified under one Extend section, in the console docs and the landing docs alike.

[ba738f5] — CI refuses to cut a release whose version files disagree with the tag.

### Fixed

[7fa06cb] — Packaging collects the data files and every bot cog by path, with a build-time guard so it can't silently regress.

[7fa06cb] — A missing built-in extension is skipped rather than taking the bot, the API and the dashboard down with it.

## [0.4.0] — 2026-06-22

Olisar gains an extension SDK and a marketplace to publish to, both authored from the console. Extensions are written in TypeScript, transpiled server-side and run in a hermetic sandbox with no ambient authority, so installing one is a decision about permissions rather than about trust.

The build published under this tag fails to launch; 0.4.1 fixes it.

### New

[ec91318] — Extensions are written in the console and run in a hermetic QuickJS sandbox with CPU, memory and wall limits.

[ec91318] — The runtime derives the executable JS from source with a vendored `typescript.js`, so it never runs untrusted compiled code.

[ec91318] — An extension can add LLM tools, slash commands with modal and button flows, knowledge and glossary seeds, a settings pane and a system-prompt note.

[ec91318] — Every built-in is an SDK extension that can be read and forked.

[ec91318] — Permissions are split into requested and granted, with an install-time consent screen.

[93c0ea4] — `.olx` bundles are source-only, content-hashed and signed with Ed25519, and an import re-transpiles and re-verifies.

[6fb04fe] — Host secrets are barred from imported and marketplace code.

[4e36010] — A Cloudflare-hosted registry serves the marketplace.

[f7f3765] — The registry runs inside free-tier R2 caps, with admin publish and deploy config.

[f4e9c21] — The console browses and installs from the marketplace.

[b1b733b] — The registry takes self-serve register, publish and yank.

[a9e053e] — Extensions publish to the marketplace from the console.

[ec4bafd] — The registry verifies a publisher through Discord.

[cc75e8d] — A verified publisher carries a badge in the console and in the bot flow.

[832ac98] — A published extension can be yanked from the console.

[5c3d50c] — In-console updates, revocation, a publisher panel and provenance columns.

[4c13811] — A six-page Build extensions guide.

### Changed

[21f8430] — CI builds the Windows release on Python 3.12, since quickjs ships no cp313 Windows wheel.

[17dfe21] — The landing page drops the MIT license claim and keeps "free and open source".

[35148e5] — The landing page footer gains a corner centerpiece with 3D parallax.

## [0.3.0] — 2026-06-20

Olisar gets the parts that make it read as a member rather than a service: an immersion pack covering presence, reactions, catch-ups and reminders, a test chat you can talk to without it remembering anything, and a bio that applies itself to Discord instead of being copy-pasted through the Developer Portal.

It also gets somewhere to send people. The landing page and a navigable docs site replace a README link.

### New

[a8eea83] — An immersion feature pack for richer, more in-character behavior.

[a8eea83] — The `get_user_status` and `who_is_in_voice` tools, per guild and behind the opt-in presence intent.

[a8eea83] — Passive emoji reactions, with a per-channel cooldown and an hourly cap.

[a8eea83] — `/catchup` digests what was said since you last spoke.

[a8eea83] — Reminders and follow-ups, with an event-dated fact creating its own follow-up.

[901e454] — A Test chat sandbox runs the full persona, knowledge base and tools with no memory, so nothing said there is saved.

[0f887b5] — Test chat folds into the Persona tab, and saving the bio applies it to Discord.

[daa11ad] — An in-app settings popup, and a Knowledge re-index with live progress.

[c7b8e49] — A Clear index button and an `/olisar clear-index` command wipe the index and halt the backfill.

[c7b8e49] — The API keys page autofills from the environment on a loopback request, and gives a remote browser nothing.

### Changed

[86d42a5] — A GitHub Pages landing page.

[490f953] — A styled docs page, linked from the landing page.

[c0cf0c9] — The setup guide lives on the docs page.

[69db051] — The setup guide and the dashboard docs are consolidated into DOCUMENTATION.md.

[23e853e] — The logos use the brand orb mark, with the shield kept for the dashboard.

[0345d23] — The security badge uses the Secure Console shield.

[c1987fa] — The download buttons know your OS, with a dropdown for the others.

### Fixed

[a8eea83] — A reasoning model's hidden thinking tokens no longer starve the visible reply into a truncated answer.

[c7b8e49] — A channel set to not indexed stops appearing as queued or indexing.

[c7b8e49] — The Knowledge card shows a live per-channel indexed count, and a finished channel keeps its place with a status chip.

## [0.2.1] — 2026-06-19

macOS was the only platform, and an update meant being handed a download page. Both change here.

### New

[f746af9] — The desktop app runs on Windows as well as macOS.

[e1d52e6] — The app updates itself in place instead of opening the download page.

[7d57192] — An operator-only control powers the bot down, behind a hold-to-confirm.

### Changed

[b2c12df] — The trust boundaries behind the Tailscale Funnel tunnel are tightened.

[f3706d9] — Unused imports and dead code are gone.

## [0.2.0] — 2026-06-19

The first published release of Olisar: a self-hosted AI Discord bot you run as a desktop app on your own machine. It runs on the free Google Gemini tier with your own keys, and everything it learns stays in a local database.

### New

[bf706af] — A Discord-OAuth admin console, reachable remotely over Tailscale Funnel with no domain and no port forwarding.

[bf706af] — Persona, persistent memory with server-wide search, a teachable knowledge base, per-channel modes, and role-based access with live permission re-checks.

[bf706af] — Member impressions, image understanding and image generation.

[bf706af] — Extensions, including a Star Citizen pack.

[07367be] — The app checks GitHub Releases on launch and offers a newer version from the tray.
