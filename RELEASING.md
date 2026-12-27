# Releasing Olisar

The desktop app checks this repo's **GitHub Releases** on launch (and every 6 hours,
and on demand from the tray → *Check for Updates…*). When a release with a **higher version
number** than the running app is found, it **installs it in place**: *Install & Restart*
downloads what changed since the installed version (or the whole `.dmg` when it can't patch),
swaps the app bundle, and relaunches into the new version.
The macOS build is signed with a Developer ID certificate and notarized by Apple, so the
swapped-in bundle carries its own valid signature and stapled ticket. (On platforms it
can't self-install yet, it opens the installer to download instead.)

So "cutting a release" = publishing a GitHub Release whose tag/version is newer than what
people are running, with the installers attached as assets.

## Channels and version numbers

Every install follows one of two channels, picked in Settings → Updates:

- **Stable** gets stable releases only.
- **Beta** gets betas and every stable release as it ships.

A server-hosted bot's VM follows the app's channel.

From 2.0 on, a stable release has **two numbers**: `2.0`, `2.1`, `2.2`. There's no third
number, so a fix after a release is simply the next release. A beta carries the number of
the stable release it leads up to, counted from 1: `2.1.beta-1`, `2.1.beta-2`, then `2.1`.
Betas sort below their own release, so a beta tester moves onto `2.1` when it ships. Releases
before 2.0 had three numbers (`1.5.0`); they still sort below everything after them.

Switching from beta to stable doesn't downgrade anyone. The install stays on its beta until a
stable release passes it. A build with no channel saved follows the kind it is, so installing
a beta by hand (the only way onto the first one, since a stable build never sees betas) joins
the beta channel.

The parsing and ordering live in [`olisar/versioning.py`](olisar/versioning.py), with ports in
[`desktop/updater.js`](desktop/updater.js) and [`web/src/version.ts`](web/src/version.ts).

## 1. Bump the version

The release version lives in **three** files, and they must all match the tag — or the
release misfires (electron-builder builds/publishes under the wrong version and the tagged
GitHub release ends up empty; this bit v0.4.0). Bump all three:

- [`desktop/package.json`](desktop/package.json) — what electron-builder builds
- [`pyproject.toml`](pyproject.toml) — the Python project version
- [`web/package.json`](web/package.json) — the dashboard

npm and electron-builder only accept semver, so the files spell the version differently
from the tag:

| Tag | Version files |
|---|---|
| `v2.0.beta-1` | `2.0.0-beta.1` |
| `v2.0` | `2.0.0` |

Then run `npm install --package-lock-only` in `web/` and `uv lock` so the lockfiles follow,
and confirm everything agrees before tagging:

```sh
python3 scripts/check_release_version.py               # do the files agree with each other?
python3 scripts/check_release_version.py v2.0.beta-1   # …and with the tag you're about to push?
```

The check names the exact string the files need when they're off, and refuses a tag that
isn't spelled as above (`v2.0.0`, `v2.0-beta.1`). CI runs it first (the `version-check` job)
and **fails the release fast** if anything is out of sync, so a mismatch can't silently ship.

### The What's new card (stable releases)

The first time the desktop app opens on a new stable release, it shows a card on what came with
it: a banner, two or three points, and a link to the release's notes
([`web/src/whatsnew.tsx`](web/src/whatsnew.tsx)). A stable release **can't be tagged without
one**: the `version-check` job fails before it opens the draft, so nothing is built or published.
A beta gets the "Updated to" toast instead and needs nothing.

Each card is two files in [`web/src/whats-new/`](web/src/whats-new), named for the release as
people read it: `2.1.webp`, the banner, and `2.1.json`, its alt text and points. Make both with
one command, from the release poster (16:9, 1280×720 or larger; the 3840×2160 renders are what
it's for):

```sh
uv run scripts/whats_new.py add 2.1 --poster poster.png \
  --alt "v2.1: what the poster's own words say" \
  --point "Stable and Beta release tracks" \
  --point "Across-the-board bot improvements"
```

Leave any of those out and it asks for them. Running it again for the same release changes
only what you pass, so `--point`s alone rewrite the points and keep the banner. It brings the
poster down to a 1280×720 WebP (about 50 KB) and checks the card against the rules the release
enforces: 2 or 3 points of 80 characters at most, and alt text that says what the banner
shows, including any words set in it. `uv run` brings Pillow for the conversion, and nothing
else from the project.

To see it, run the console against the mock (`cd web && USAGE_MOCK=1 npx vite`) and open
`/?update=stable&whatsnew=2.1`. Before tagging, check it the way CI will:

```sh
python3 scripts/whats_new.py check v2.1
```

The card's **Full changelog** link opens the release's tag page, so paste the notes into the
release (§4) before it's published.

## 2. Signing & notarization (macOS, one-time setup)

The macOS `.dmg` is signed with a **Developer ID Application** certificate and **notarized**
by Apple, so it opens without a Gatekeeper detour. Windows is still unsigned.

Nothing here is required to *build* — with no certificate and no credentials the build logs a
warning, skips signing and notarization, and produces the same unsigned `.dmg` it always did.
Set it up once and every release after that is signed.

**What gets signed and notarized.** Every executable inside the bundle — the Electron helpers,
the PyInstaller backend in `Resources/backend` (its `.so`/`.dylib`s and the bundled Python), and
the `olisar-funnel` helper — is signed with the hardened runtime and the entitlements in
[`desktop/build/entitlements.mac.plist`](desktop/build/entitlements.mac.plist). Then the `.app`
is notarized and stapled (electron-builder), the `.dmg` is signed, and the `.dmg` is notarized
and stapled too ([`desktop/build/notarize-dmg.js`](desktop/build/notarize-dmg.js)). Both halves
matter: the stapled image mounts without a prompt, and the stapled app inside it stays valid
when the updater copies it out.

> **The `signIgnore` list in `desktop/package.json`.** electron-builder signs every file it
> thinks is binary, which in the backend means ~1,700 `babel` locale tables and `pytz` zone
> files — pure data, not code, and each one costs a round trip to Apple's timestamp server
> (that alone was most of a ~20-minute build). Skipping those two trees drops the work to the
> ~116 real Mach-O files. They're still covered by the app bundle's own seal, so nothing goes
> unverified. Add to the list if a dependency ever ships another large data tree.

### Locally

You need the *Developer ID Application* certificate in your login keychain (Xcode →
Settings → Accounts → Manage Certificates, or the [Developer portal](https://developer.apple.com/account/resources/certificates)),
and an [app-specific password](https://support.apple.com/en-us/102654) for an Apple ID on the
team. Local builds authenticate exactly the way CI does, so "works on my machine" actually
predicts the release job.

Park the password in your keychain once. Omitting the value after `-w` makes `security` prompt
for it twice, so it never lands in your shell history:

```sh
security add-generic-password -s olisar-notary -a "you@example.com" -w
```

Then, in the shell you build from:

```sh
export APPLE_ID="you@example.com"
export APPLE_APP_SPECIFIC_PASSWORD=$(security find-generic-password -s olisar-notary -w)
```

The first signed build pops a keychain prompt for the signing key — choose **Always Allow**.

To check the shell you're about to build from before you spend a build on it:

```sh
scripts/check_mac_signing.sh
```

It resolves the certificate and the notarization credentials exactly the way the build does,
authenticates against Apple without submitting anything, and names every problem it finds.

> **Not `notarytool store-credentials` / `APPLE_KEYCHAIN_PROFILE`.** electron-builder always
> passes `mac.notarize.teamId` through to `@electron/notarize`, whose validator counts *any*
> `teamId` as password credentials — so adding a keychain profile on top fails the build with
> "Cannot use password credentials, API key credentials and keychain credentials at once". A
> stored profile is still fine for `npm run notarize:dmg` on its own; it just can't drive the
> `.app` half. If both are set, the Apple ID wins and the profile is ignored.

### In CI

Add these repository secrets (Settings → Secrets and variables → Actions). Leave them unset
and the release job just builds unsigned:

| Secret | What it is |
| --- | --- |
| `MACOS_CERTIFICATE` | The Developer ID Application certificate exported from Keychain Access as a `.p12`, base64-encoded: `base64 -i cert.p12 \| pbcopy` |
| `MACOS_CERTIFICATE_PASSWORD` | The password you set when exporting the `.p12` |
| `APPLE_ID` | An Apple ID on the developer team |
| `APPLE_APP_SPECIFIC_PASSWORD` | An [app-specific password](https://support.apple.com/en-us/102654) for that Apple ID |
| `APPLE_TEAM_ID` | `2R2HK79MH6` (also pinned in `desktop/package.json` as `config.appleTeamId`, which the build uses when this is unset) |

**Prove them before you tag.** Run the **macOS signing preflight** workflow (Actions →
*macOS signing preflight* → *Run workflow*). It runs the same
[`scripts/check_mac_signing.sh`](scripts/check_mac_signing.sh) against the repository secrets
and takes about a minute — a green run means the next tag produces a signed, notarized `.dmg`.
Do this after adding or rotating any secret above. Release builds run it as their first job,
so a bad secret fails there instead of ten minutes into the macOS build.

> **Why it exists.** `release.yml` only triggers on a `v*` tag, so a signing secret used to be
> untestable except by cutting a release. v1.4.0 burned four tagged builds discovering that
> `MACOS_CERTIFICATE` was unset: electron-builder read the empty `CSC_LINK` as a *path*,
> resolved it to the working directory, and failed with `⨯ …/desktop not a file` — an error
> that names neither signing nor the secret. That release shipped from a local build instead.

## 3. Build & publish

### Automated (recommended)

Push a tag and let CI build and publish — see
[`.github/workflows/release.yml`](.github/workflows/release.yml):

```sh
git tag v2.0.beta-1
git push origin v2.0.beta-1
```

A release also carries the **server bundles**, which the app downloads onto a Mac or a Windows PC
that hosts a bot ([`olisar/runtime/native.py`](olisar/runtime/native.py)). Each is a `.tar.gz` of
the same PyInstaller backend and Tailscale helper the installer has:

| Asset | Built by |
| --- | --- |
| `olisar-server-macos-arm64.tar.gz` | the macOS job, from the signed app |
| `olisar-server-macos-x64.tar.gz` | its own job on an Intel runner, unsigned |
| `olisar-server-windows-x64.tar.gz` | the Windows job |

The app finds them by name on the release a server is moving to, so a release without them leaves
Mac and Windows servers on the one they have. Linux servers use the Docker image.

The workflow builds **both** installers in parallel — macOS (Apple-Silicon `.dmg`) and
Windows (`.exe`) — each running the full chain (Tailscale sidecar → dashboard → PyInstaller
backend → electron-builder) on its own runner, alongside the server image, and both installers
land on the same `v<tag>` GitHub Release using the repo's `GITHUB_TOKEN`. A beta is published as
a **pre-release**, which keeps it off every stable install, and the server image's `:latest`
tag only moves for a stable release. To point `:latest` somewhere else (back to the previous
release after a bad one, say), run the **Point :latest at a release** workflow from the
Actions tab with a stable tag. It copies that release's image instead of rebuilding it.

**The release is a draft until everything is on it.** The `version-check` job opens it as a
draft (already marked pre-release for a beta), the macOS and Windows jobs attach their
installers to that draft, and the last job, `publish`, makes it live. `publish` waits on the
macOS, Intel server bundle, Windows and server-image jobs, checks that the `.dmg`, the `.exe` and
the three server bundles are attached, then runs
`gh release edit --draft=false`, keeping a beta a pre-release and marking a stable release
**Latest**. Nobody outside the repo can see a draft: not the desktop updaters, not a VM moving
to the release, not `/releases/latest`. So a release is never seen half-built. Publishing from
whichever build finished first used to put it live minutes before the rest: v2.0.beta-4 was up
for two minutes without its `.dmg` and five without its server image.

If a build fails, the release stays a draft and nothing ships. For a flake (a notarization
timeout, a runner hiccup), use **Re-run failed jobs** on the same run; `publish` runs after
them, and the re-run reuses the draft rather than opening a second one. A failure that needs a
code change needs a new tag, so delete that tag's draft and cut the next version. The draft is on
the [Releases](https://github.com/gcrft123/olisar/releases) page for maintainers meanwhile, and a
title or notes written into it before it goes live are kept.

Both jobs build with `--publish never` and upload with `gh`. electron-builder can only
publish to a tag spelled `v` + the package.json version (`v2.0.0-beta.1`), which isn't the
release's tag. macOS has a second reason: it signs and notarizes first, and stapling the
notarization ticket rewrites the `.dmg`, so it can't be published until Apple has answered.
Expect the macOS job to take ~10 minutes longer than it used to: two notarization round
trips (the `.app`, then the `.dmg`), each a few minutes at Apple.

### Manual

From the repo root (a Homebrew Python 3.13, [uv](https://docs.astral.sh/uv/), Node 18+,
and Go for the sidecar):

```sh
# 0. the checks CI would run first (a beta passes the second)
python3 scripts/check_release_version.py v2.1 && python3 scripts/whats_new.py check v2.1

# 1. (once) build the Tailscale Funnel helper — see desktop/resources/README.md
cd desktop/funnel-sidecar && GOOS=darwin GOARCH=arm64 go build -ldflags="-s -w" -o ../resources/olisar-funnel . && cd ../..

# 2. dashboard + backend
cd web && npm install && npm run build && cd ..
uv run pyinstaller desktop/backend.spec --noconfirm --clean

# 3. build, sign and notarize the .dmg  (see §2 for APPLE_KEYCHAIN_PROFILE)
cd desktop && npm install && npm run release:mac

# 4. open a draft, attach the .dmg, then publish (drop --prerelease for a stable release)
gh release create v2.0.beta-1 --draft --title "v2.0.beta-1" --notes "…" --prerelease
gh release upload v2.0.beta-1 out/Olisar-2.0.0-beta.1-arm64.dmg --clobber
npm run delta:mac && gh release upload v2.0.beta-1 out/*.delta.pack out/*.delta.json.gz --clobber
gh release edit v2.0.beta-1 --draft=false
```

Publish last, as CI does: a release created without `--draft` is live, and offered to every
install on its channel, before its installer is on it.

`npm run release:mac` = `npm run dist:mac` (build + sign + notarize + staple the `.app`,
then build and sign the `.dmg`) followed by `npm run notarize:dmg` (notarize + staple the
`.dmg`, then verify the lot with `codesign`, `stapler` and `spctl`). Publishing is a separate
step on purpose — electron-builder starts uploading an artifact the moment it's written, and
stapling rewrites the file.

`npm run delta:mac` reads the finished `.dmg` and writes two more files: `.delta.pack`, the app's
contents cut into compressed chunks, and `.delta.json.gz`, the list of which chunks make up each
file. An installed Mac app compares the list with its own files and downloads only the chunks it
lacks (`desktop/delta.js`), then checks every file's SHA-256 and the signature before swapping. Run
it last, since stapling changes the app. A release without the two files is updated from the
whole `.dmg`, and so is any install the patch doesn't work out for. In CI this step can't fail
the release.

On **Windows**, which isn't signed, `npm run dist:win` builds the installer into
`desktop/out/`; upload the `.exe` the same way. Build its Tailscale helper with
`-tags=ts_omit_syspolicy`: Windows refuses Tailscale's Group Policy reader in a scheduled task with
nobody signed in, which is how a Windows server runs.

A manual release needs the three server bundles too. The *Release* workflow's rehearsal run
(Actions → *Release* → *Run workflow*) builds them and keeps them as artifacts.

## 4. Write the release notes

A release has two write-ups: the changelog, which records every change, and the GitHub
Release notes, which tell the people running Olisar what they'll notice.

### The changelog

[`CHANGELOG.md`](CHANGELOG.md) entries go under `## [Unreleased]` as the work is done, by
hand — never generated from commit subjects or `git log` afterwards. A version with nothing
written under it shouldn't go out.

A beta doesn't get a heading and leaves `## [Unreleased]` in place, so the section keeps
growing through the betas. Cutting a stable release renames that section to
`## [2.1] — YYYY-MM-DD` (em dash, ISO date) and leaves `## [Unreleased]` empty above it.

The shape of a section:

```markdown
## [2.1] — 2026-09-13

One or two paragraphs on what was wrong and what the release does about it.
The reasoning lives here.

### Changed

[90ad8a4] — The exporter writes one file per locale instead of one combined file.

[90ad8a4] — `--locale` picks a single one.
```

- Newest release first; `## [Unreleased]` sits at the top and is empty between releases.
- Groups are `### New`, `### Changed`, `### Fixed`, in that order. Omit the empty ones; don't
  invent other names.
- Every entry is one change on one line: the short hash of the commit carrying it, an em dash,
  then one plain sentence. Hashes are plain text, not links.
- Entries are paragraphs separated by blank lines, not bullets, and never wrap.
- A commit that changed several things gets several entries; an entry covering more than one
  commit gets split by commit.
- The summary carries the why, the entries carry the what. Don't restate one in the other.

### The GitHub Release notes

The release notes are written from the changelog for a Discord server owner running Olisar, not
a contributor, so they skip what that reader wouldn't notice (CI, tests, internals) and group
small things together. Be specific, but not so specific it takes knowing the code to follow.

A beta's notes cover only what reached `## [Unreleased]` since the previous beta, or since the
last stable release for a `.beta-1`; `git diff v2.1.beta-1 -- CHANGELOG.md` shows it. An entry
reworded since then isn't a new change, so it stays out. A stable release's notes cover every
beta that led up to it.

Title the release **`v2.1: <what it does>`** (or **`v2.1.beta-1: <what it does>`**), in plain
words and joining two headline changes with `+`, as in `v2.1: Redesigned onboarding + faster
replies`. The notes are a summary of at most 250 words, then bullets:

```markdown
Setup used to take three trips to the Discord Developer Portal. It now reads what it can from
the bot token and ends with an invite link.

### New
* Bot controls, settings, and log out are in a drawer on the sidebar.
* Change the bot's Tailscale link by renaming it under Settings > Remote access.
* Other: tooltips, settings hint text.

### Changed
* Settings edits from Discord are gated behind the tool PIN.
* Other: onboarding shape size, sidebar animation tweaks.

### Fixed
* Olisar no longer answers the same message twice.
```

- Groups are `### New`, `### Changed`, `### Fixed`, in that order; omit the empty ones.
- One change per bullet, said plainly. Menu paths use `>`.
- The last bullet of a group can be `Other:` and a comma-separated list of small changes.
- Every stable release comes with a 16:9 poster, and its [What's new card](#the-whats-new-card-stable-releases) is cut from it. Betas don't need one.

CI opens the GitHub Release with an **empty body**, so paste the title and notes in, into the
draft while the builds run or once it's published (publishing leaves them alone):

```sh
gh release edit v2.1 --title "v2.1: …" --notes-file notes.md
```

## 5. Verify

Once the `publish` job is green, running an older build on the right channel (a beta needs
Settings → Updates → **Beta**), open the tray → **Check for Updates…**. It should report the new
version and offer **Install & Restart** (**Download** on a build that can't install itself).
(Or wait — it polls automatically a few seconds after launch and every 6 hours.) Before
`publish` finishes it should still say you're up to date.

> **Cross-platform:** the tag-push CI builds macOS *and* Windows automatically. The updater
> picks the `.exe` asset on Windows and the `arm64.dmg` on Apple-Silicon macOS, and self-installs
> on both (macOS swaps the `.app`; Windows runs the NSIS installer). To build a Windows
> installer by hand instead, run `npm run dist:win` on a Windows machine.
