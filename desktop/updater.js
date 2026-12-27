// GitHub Releases updater for the Olisar desktop app.
//
// Olisar doesn't use Squirrel/electron-updater — it applies updates itself: on macOS it builds
// the new Olisar.app from the installed one and the parts of the release that changed
// (delta.js), or downloads the release .dmg and copies the app out of it when it can't, and a
// detached script swaps it over the running one and relaunches; on Windows it downloads the
// NSIS installer and runs it (which closes the app, installs over it, and relaunches).
// Non-packaged / unsupported builds fall back to opening the installer download.
//
// The macOS .app inside the .dmg is signed and notarized with its ticket stapled (see
// RELEASING.md), so the copy this lands in /Applications validates on its own — no online
// check, no Gatekeeper prompt.
//
// It follows the install's update channel: stable reads GitHub's latest release (never a
// pre-release), beta takes the newest release of either kind. The channel is chosen in the
// dashboard and stored by the backend in updates.json in the data directory, which is this
// app's userData (main.js hands it over as OLISAR_DATA_DIR), so it's read fresh from there
// before every check. See olisar/updates.py.

const https = require('https')
const fs = require('fs')
const path = require('path')
const os = require('os')
const crypto = require('crypto')
const zlib = require('zlib')
const { spawn, execFile } = require('child_process')
const { app, dialog, shell, Notification } = require('electron')
const delta = require('./delta')

const REPO = 'gcrft123/olisar'
const LATEST_URL = `https://api.github.com/repos/${REPO}/releases/latest`
const RELEASES_URL = `https://api.github.com/repos/${REPO}/releases?per_page=30`
const RELEASES_PAGE = `https://github.com/${REPO}/releases/latest`

let available = null        // the newest update found, or null
let notifiedVersion = null  // suppress repeat background prompts for the same version
let installing = false      // an update download/swap is in progress
let progress = null         // what the window's update screen shows, or null when there's none
let abortDownload = null    // calls off the download, the one step the screen's Cancel reaches
let abortInstall = null     // calls off the whole install, until it commits (see abandonInstall)
let installRun = null       // settles once the running install has finished or been put back
let getMainWindow = () => null
let showWindow = () => {}   // main.js: show the dashboard window, creating it if it's gone
let stopBackend = async () => {}  // main.js: stop the backend (and every bot) and wait for it

// main.js calls this so the updater can show download progress on the dock/taskbar icon,
// bring the window forward for the update screen, and stop the backend before it quits.
function init(opts = {}) {
  if (typeof opts.getMainWindow === 'function') getMainWindow = opts.getMainWindow
  if (typeof opts.showWindow === 'function') showWindow = opts.showWindow
  if (typeof opts.stopBackend === 'function') stopBackend = opts.stopBackend
}

// ── fetch + version compare ─────────────────────────────────────────────────

// The last answer to each URL and its ETag. GitHub answers an unchanged one with an empty 304,
// which doesn't count against its hourly limit; the beta list is 370 KB otherwise (60 gzipped).
const answers = new Map()

function getJson(url, redirects = 0) {
  return new Promise((resolve, reject) => {
    const known = answers.get(url)
    const headers = { 'User-Agent': 'Olisar-Updater', Accept: 'application/vnd.github+json', 'Accept-Encoding': 'gzip' }
    if (known) headers['If-None-Match'] = known.etag
    const req = https.get(
      url,
      { headers, timeout: 8000 },
      (res) => {
        if ([301, 302, 307, 308].includes(res.statusCode) && res.headers.location && redirects < 3) {
          res.resume()
          return resolve(getJson(res.headers.location, redirects + 1))
        }
        if (res.statusCode === 304 && known) { res.resume(); return resolve(known.data) }
        if (res.statusCode === 404) { res.resume(); return resolve(null) } // no releases yet
        if (res.statusCode !== 200) { res.resume(); return reject(new Error(`GitHub API HTTP ${res.statusCode}`)) }
        const parts = []
        res.on('data', (c) => parts.push(c))
        res.on('error', reject)
        res.on('end', () => {
          try {
            const body = Buffer.concat(parts)
            const data = JSON.parse(res.headers['content-encoding'] === 'gzip' ? zlib.gunzipSync(body) : body)
            if (res.headers.etag) answers.set(url, { etag: res.headers.etag, data })
            resolve(data)
          } catch (e) { reject(e) }
        })
      },
    )
    req.on('error', reject)
    req.on('timeout', () => { req.destroy(); reject(new Error('timeout')) })
  })
}

// ── versions (a port of olisar/versioning.py; keep them in step) ─────────────
// Stable is "2.0", a beta leading up to it is "2.0.beta-1", and this app reports itself in
// the semver spelling its package.json needs ("2.0.0-beta.1"). Releases before 2.0 had three
// numbers ("1.5.0").

const VERSION_RE = /^v?(\d+)\.(\d+)(?:\.(\d+))?(?:[.-]?(?:beta|b)[.-]?(\d+))?$/i

function parseVersion(v) {
  const m = VERSION_RE.exec(String(v || '').trim())
  if (!m) return null
  return { major: +m[1], minor: +m[2], patch: +(m[3] || 0), beta: m[4] ? +m[4] : null }
}

// A beta sorts below the stable release it leads up to: 2.0.beta-9 < 2.0.
function sortKey(v) {
  const p = parseVersion(v)
  if (!p) {
    const nums = (String(v || '').match(/\d+/g) || []).slice(0, 3).map(Number)
    while (nums.length < 3) nums.push(0)
    return [...nums, 1, 0]
  }
  return p.beta === null ? [p.major, p.minor, p.patch, 1, 0] : [p.major, p.minor, p.patch, 0, p.beta]
}

function isNewer(remote, local) {
  const a = sortKey(remote)
  const b = sortKey(local)
  for (let i = 0; i < a.length; i++) if (a[i] !== b[i]) return a[i] > b[i]
  return false
}

function isBeta(v) {
  const p = parseVersion(v)
  return !!(p && p.beta !== null)
}

// "2.0.0-beta.1" -> "2.0.beta-1", "2.0.0" -> "2.0", "1.5.0" stays "1.5.0".
function displayVersion(v) {
  const p = parseVersion(v)
  if (!p) return String(v || '').trim().replace(/^v/i, '')
  let base = `${p.major}.${p.minor}`
  if (p.patch || p.major < 2) base += `.${p.patch}`
  return p.beta === null ? base : `${base}.beta-${p.beta}`
}

// The install's update channel. With no choice saved, a beta build follows beta: the first
// beta has to be installed by hand, and that should be all it takes to join.
function channel() {
  try {
    const saved = JSON.parse(fs.readFileSync(path.join(app.getPath('userData'), 'updates.json'), 'utf8')).channel
    if (saved === 'stable' || saved === 'beta') return saved
  } catch { /* no choice saved yet */ }
  return isBeta(app.getVersion()) ? 'beta' : 'stable'
}

// The newest release `ch` should offer. Stable also refuses a beta-shaped tag that wasn't
// flagged as a pre-release, so a hand-published beta can't reach every stable install.
function pickRelease(releases, ch) {
  let best = null
  for (const rel of releases || []) {
    const tag = String((rel && rel.tag_name) || '').trim()
    if (!rel || rel.draft || !parseVersion(tag)) continue
    if (ch !== 'beta' && (rel.prerelease || isBeta(tag))) continue
    if (!best || isNewer(tag, best.tag_name)) best = rel
  }
  return best
}

// Pick the installer asset for this platform/arch from a release's assets.
function assetForPlatform(release) {
  const assets = release.assets || []
  const ext = process.platform === 'win32' ? '.exe' : process.platform === 'darwin' ? '.dmg' : '.appimage'
  const matches = assets.filter((a) => (a.name || '').toLowerCase().endsWith(ext))
  if (process.platform === 'darwin') {
    const arch = process.arch === 'arm64' ? 'arm64' : 'x64'
    const byArch = matches.find((a) => (a.name || '').toLowerCase().includes(arch))
    if (byArch) return byArch
  }
  return matches[0] || null
}

// The files a macOS install can patch itself with, when the release has them for this arch and
// GitHub recorded the list's SHA-256 (what makes the list, and so the patched app, trusted).
function deltaForPlatform(release) {
  if (process.platform !== 'darwin') return null
  const arch = process.arch === 'arm64' ? 'arm64' : 'x64'
  const find = (ext) => (release.assets || []).find((a) => (a.name || '').toLowerCase().endsWith(`${arch}${ext}`))
  const list = find('.delta.json.gz')
  const pack = find('.delta.pack')
  if (!list || !pack || !list.digest) return null
  return { listUrl: list.browser_download_url, listSize: list.size || 0, listDigest: list.digest, packUrl: pack.browser_download_url }
}

async function fetchUpdate() {
  const ch = channel()
  const data = await getJson(ch === 'beta' ? RELEASES_URL : LATEST_URL)
  const rel = pickRelease(Array.isArray(data) ? data : data ? [data] : [], ch)
  if (!rel) return null
  const tag = rel.tag_name.trim()
  if (!isNewer(tag, app.getVersion())) return null
  const asset = assetForPlatform(rel)
  return {
    version: displayVersion(tag),
    downloadUrl: asset ? asset.browser_download_url : (rel.html_url || RELEASES_PAGE),
    pageUrl: rel.html_url || RELEASES_PAGE,
    hasInstaller: !!asset,
    // What the installer should be, per GitHub: its size, and "sha256:<hex>" (assets uploaded
    // before GitHub started recording digests have none). The download is checked against both.
    size: (asset && asset.size) || 0,
    digest: (asset && asset.digest) || null,
    delta: asset ? deltaForPlatform(rel) : null,
  }
}

// ── public API ──────────────────────────────────────────────────────────────

function getAvailableUpdate() { return available }
function isInstalling() { return installing }
function getProgress() { return progress }
// Once the bots are stopping there's no going back: the swap script or the installer has been
// handed the update and the app is about to quit. Until then a quit calls it off.
function isCommitted() { return !!progress && (progress.phase === 'shutdown' || progress.phase === 'restart') }
function openDownload() { shell.openExternal(available ? available.downloadUrl : RELEASES_PAGE) }

// Whether this build can apply an update itself (vs. just opening the download). macOS
// swaps the .app bundle; Windows runs the NSIS installer (which replaces + relaunches).
function canSelfUpdate() {
  if (!app.isPackaged) return false
  if (process.platform === 'darwin') return !!currentAppPath()
  if (process.platform === 'win32') return true
  return false
}

// Check the latest release. `interactive` = user-triggered (always shows a dialog);
// otherwise a quiet background poll (toast once per version). Never throws.
async function checkForUpdates({ interactive = false } = {}) {
  if (installing) return available
  let update = null
  try {
    update = await fetchUpdate()
  } catch (err) {
    if (interactive) {
      dialog.showMessageBox({ type: 'warning', message: 'Could not check for updates', detail: String(err && err.message ? err.message : err), buttons: ['OK'] })
    }
    return available
  }
  available = update
  if (!update) {
    if (interactive) {
      dialog.showMessageBox({ type: 'info', message: "You're up to date", detail: `Olisar ${displayVersion(app.getVersion())} is the latest ${channel() === 'beta' ? 'beta' : 'version'}.`, buttons: ['OK'] })
    }
    return null
  }
  // In the background, a build that installs updates itself waits for the release's installer
  // before it says anything. A release seen mid-upload used to be toasted as a download, which
  // used up the version's one toast, so the install toast never came once the .dmg landed.
  if (interactive) promptInstall(update)
  else if (notifiedVersion !== update.version && (update.hasInstaller || !canSelfUpdate())) {
    notifiedVersion = update.version
    toastUpdate(update)
  }
  return update
}

function promptInstall(update) {
  if (canSelfUpdate() && update.hasInstaller) {
    dialog
      .showMessageBox({
        type: 'info',
        buttons: ['Install & Restart', 'Later'],
        defaultId: 0,
        cancelId: 1,
        message: `Olisar ${update.version} is available`,
        detail: `You're on ${displayVersion(app.getVersion())}. Olisar can download it and restart into the new version.`,
      })
      .then(({ response }) => { if (response === 0) installUpdate(update) })
  } else {
    dialog
      .showMessageBox({
        type: 'info',
        buttons: ['Download', 'Later'],
        defaultId: 0,
        cancelId: 1,
        message: `Olisar ${update.version} is available`,
        detail: `You're on ${displayVersion(app.getVersion())}. Download the new installer to update.`,
      })
      .then(({ response }) => { if (response === 0) shell.openExternal(update.downloadUrl) })
  }
}

function toastUpdate(update) {
  if (!Notification.isSupported()) return
  const selfUpdate = canSelfUpdate() && update.hasInstaller
  const n = new Notification({
    title: `Olisar ${update.version} is available`,
    body: selfUpdate ? 'Click to install and restart.' : 'Click to download the update.',
  })
  n.on('click', () => { if (selfUpdate) installUpdate(update); else shell.openExternal(update.downloadUrl) })
  n.show()
}

// ── in-place install (macOS) ────────────────────────────────────────────────

// /…/Olisar.app/Contents/MacOS/Olisar -> /…/Olisar.app
function currentAppPath() {
  const exe = process.execPath || ''
  const i = exe.indexOf('.app/')
  return i === -1 ? null : exe.slice(0, i + 4)
}

function setProgress(fraction) {
  const win = getMainWindow()
  if (win && !win.isDestroyed()) win.setProgressBar(fraction)
}

// ── the update screen ───────────────────────────────────────────────────────
// While an install runs, the window shows a full-screen account of it (web/src/updating.tsx)
// that covers the console so nothing in it can be changed underneath. It's fed from here: the
// steps this platform takes, which one is running, the download's bytes, and how it failed.
// A window that loads mid-update reads the same state through updates:state.

const STEPS = process.platform === 'win32'
  ? ['download', 'shutdown', 'restart']              // the installer unpacks, installs and relaunches
  : ['download', 'unpack', 'shutdown', 'restart']

let lastSent = 0
function report(next) {
  progress = next
  // Download chunks arrive thousands of times a second; the screen needs a few updates a second.
  const now = Date.now()
  const finished = next && next.total && next.received >= next.total
  if (next && next.phase === 'download' && next.received && !finished && now - lastSent < 120) return
  lastSent = now
  const win = getMainWindow()
  if (win && !win.isDestroyed()) win.webContents.send('updates:progress', progress)
}

function step(phase, extra = {}) {
  report({ ...progress, phase, ...extra })
}

// The screen's Cancel. Only the download can be called off from there; after it, the screen
// shows the install through.
function cancelInstall() {
  if (progress && progress.phase === 'download' && abortDownload) abortDownload()
}

// Quitting calls off an install that hasn't committed, Unpack included, and waits while it puts
// things back: the copy stopped, the disk image detached, the half-made copy of the new app and
// the temp files removed. A quit mid-Unpack used to exit partway through the copy and leave all
// of that behind, or let the copy finish and start the swap script, which then reopened the app
// that had just been quit. Returns a promise that settles once the install is undone, or null
// when there's nothing to call off.
function abandonInstall() {
  if (!installing || isCommitted() || !abortInstall) return null
  abortInstall()
  return installRun
}

// The screen's way back to the console after a failure.
function dismissFailure() {
  if (progress && progress.phase === 'failed') report(null)
}

// Aborting `signal` kills the command and rejects with an AbortError, once it has exited.
function execFileP(cmd, args, signal) {
  return new Promise((resolve, reject) => {
    const child = execFile(cmd, args, { maxBuffer: 1 << 20, signal }, (err, stdout, stderr) => {
      if (!err) return resolve(stdout)
      // The message repeats the whole command line; what went wrong is stderr's last line.
      err.detail = String(stderr || '').trim().split('\n').pop() || undefined
      // Node reports the abort as soon as it sends the kill. Waiting for the exit means a copy
      // being called off has stopped writing before its half-made output is removed.
      if (err.name === 'AbortError' && child.exitCode === null && child.signalCode === null) child.once('exit', () => reject(err))
      else reject(err)
    })
  })
}

// ── what went wrong, in words ───────────────────────────────────────────────
// The update screen shows a failure as a sentence someone can act on, with the system's own
// reason after it in brackets so it can still be quoted in a report. Errors this file raises
// itself are sentences already (`plain`); the rest are put into words here.

const plain = (message) => Object.assign(new Error(message), { plain: true })
const UNREACHABLE = new Set(['ENOTFOUND', 'EAI_AGAIN', 'ECONNREFUSED', 'ECONNRESET', 'ETIMEDOUT', 'ENETUNREACH', 'EHOSTUNREACH'])

function describeFailure(err, phase) {
  const reason = String((err && (err.detail || err.message)) || err)
  if (err && err.plain) return reason
  if (err && err.status) {
    return err.status === 404
      ? "The download isn't on GitHub anymore (HTTP 404)."
      : `GitHub couldn't send the download (HTTP ${err.status}).`
  }
  if (err && err.code === 'ENOSPC') return "There isn't enough free disk space for the update."
  if (err && UNREACHABLE.has(err.code)) return `Couldn't reach GitHub (${reason}).`
  if (phase === 'unpack') return `Couldn't unpack the update (${reason}).`
  return `The download failed (${reason}).`
}

// `onProgress(received, total)`; total is 0 when the server doesn't say. Aborting `signal`
// rejects with an AbortError.
function downloadFile(url, dest, onProgress, signal, redirects = 0) {
  return new Promise((resolve, reject) => {
    let file = null
    const fail = (e) => {
      if (file) { file.destroy(); try { fs.unlinkSync(dest) } catch { /* ignore */ } }
      reject(e)
    }
    const req = https.get(url, { headers: { 'User-Agent': 'Olisar-Updater' }, timeout: 60000, signal }, (res) => {
      if ([301, 302, 303, 307, 308].includes(res.statusCode) && res.headers.location && redirects < 5) {
        res.resume()
        return resolve(downloadFile(res.headers.location, dest, onProgress, signal, redirects + 1))
      }
      if (res.statusCode !== 200) {
        res.resume()
        return reject(Object.assign(new Error(`HTTP ${res.statusCode}`), { status: res.statusCode }))
      }
      const total = parseInt(res.headers['content-length'] || '0', 10)
      let got = 0
      file = fs.createWriteStream(dest)
      res.on('data', (c) => { got += c.length; if (onProgress) onProgress(got, total) })
      // A connection dropped partway through ends the response, not the request. Without this
      // the promise never settled and the install sat on a half-written file for good.
      const interrupted = () => fail(plain('The download was interrupted.'))
      res.on('error', interrupted)
      res.on('aborted', interrupted)
      res.pipe(file)
      file.on('finish', () => file.close(() => {
        if (total && got < total) reject(plain('The download was interrupted.'))
        else resolve(dest)
      }))
      file.on('error', fail)
    })
    req.on('error', fail)
    req.on('timeout', () => req.destroy(plain('The download timed out.')))
  })
}

// ── downloading in pieces ───────────────────────────────────────────────────
// GitHub's file server often holds one connection to a fraction of what the line can do, so a
// file is fetched as ranges over several. A piece that breaks off is picked up from where it
// stopped rather than failing the whole download.
const LANES = 8
const PIECE = 8 * 1024 * 1024
const PIECE_TRIES = 4

// The first `redirects` hops of `url`, asked for `range`: the response, not yet read, and where
// it came from. GitHub redirects each asset to a signed address that every range can share.
function openRange(url, start, end, { agent, signal }, redirects = 0) {
  return new Promise((resolve, reject) => {
    const headers = { 'User-Agent': 'Olisar-Updater', Range: `bytes=${start}-${end - 1}` }
    const req = https.get(url, { headers, timeout: 60000, agent, signal }, (res) => {
      if ([301, 302, 303, 307, 308].includes(res.statusCode) && res.headers.location && redirects < 5) {
        res.resume()
        return resolve(openRange(res.headers.location, start, end, { agent, signal }, redirects + 1))
      }
      resolve({ res, url })
    })
    req.on('error', reject)
    req.on('timeout', () => req.destroy(plain('The download timed out.')))
  })
}

// Read bytes [start, end) of `url`, handing each piece to `onData(bytes, offset)` as it comes.
// A signed address stops working after a while, which a slow line can outlast: `origin`, the
// asset's own address, is then asked for a fresh one.
async function readRange(url, start, end, onData, opts) {
  let at = start
  for (let attempt = 1; at < end; attempt++) {
    try {
      const { res } = await openRange(url, at, end, opts)
      const from = /^bytes (\d+)-/.exec(res.headers['content-range'] || '')
      if (res.statusCode !== 206 || !from || +from[1] !== at) {
        res.destroy()
        throw Object.assign(new Error(`HTTP ${res.statusCode}`), { status: res.statusCode, final: res.statusCode < 500 && res.statusCode !== 429 })
      }
      for await (const bytes of res) {
        if (at + bytes.length > end) throw new Error('more bytes than asked for')
        await onData(bytes, at)
        at += bytes.length
      }
      if (at < end) throw plain('The download was interrupted.')
    } catch (err) {
      if (!opts.signal.aborted && [401, 403, 410].includes(err.status) && opts.origin && url !== opts.origin) {
        url = opts.origin
        continue
      }
      if (opts.signal.aborted || err.final || err.code === 'ENOSPC' || attempt >= PIECE_TRIES) throw err
      await new Promise((resolve) => setTimeout(resolve, 250 * attempt))
    }
  }
}

// Download `url` to `dest` over several connections; downloadFile when the server won't.
async function downloadInPieces(url, dest, onProgress, signal) {
  const agent = new https.Agent({ keepAlive: true, maxSockets: LANES })
  try {
    const first = await openRange(url, 0, 1, { agent, signal })
    const total = +(/^bytes 0-0\/(\d+)$/.exec(first.res.headers['content-range'] || '') || [])[1]
    if (first.res.statusCode !== 206 || !total) {
      first.res.destroy()
      return await downloadFile(url, dest, onProgress, signal)
    }
    first.res.resume()
    const pieces = []
    for (let start = 0; start < total; start += PIECE) pieces.push([start, Math.min(start + PIECE, total)])
    const file = await fs.promises.open(dest, 'w')
    let got = 0
    try {
      await delta.pooled(pieces, LANES, ([start, end]) => readRange(first.url, start, end, async (bytes, at) => {
        await file.write(bytes, 0, bytes.length, at)
        got += bytes.length
        if (onProgress) onProgress(got, total)
      }, { agent, signal, origin: url }))
    } catch (err) {
      try { fs.rmSync(dest, { force: true }) } catch { /* ignore */ }
      throw err
    } finally {
      await file.close()
    }
    return dest
  } finally {
    agent.destroy()
  }
}

function sha256(file) {
  return new Promise((resolve, reject) => {
    const hash = crypto.createHash('sha256')
    fs.createReadStream(file)
      .on('error', reject)
      .on('data', (c) => hash.update(c))
      .on('end', () => resolve(hash.digest('hex')))
  })
}

// Content-Length only catches a download cut short when the server sends one. A response that
// ends by closing the connection has none, so cut off early it looked finished, and a file
// damaged on the way looked fine too. So the file has to be the one the release lists: the
// same size, and the same SHA-256 when GitHub has one. Anything else is deleted.
async function verifyDownload(file, { size, digest }) {
  const corrupted = (why) => {
    try { fs.rmSync(file, { force: true }) } catch { /* ignore */ }
    return plain(`The download was corrupted (${why}).`)
  }
  const got = fs.statSync(file).size
  if (size && got !== size) throw corrupted(`${got} bytes of ${size}`)
  const want = /^sha256:([0-9a-f]{64})$/i.exec(String(digest || ''))
  if (want && (await sha256(file)) !== want[1].toLowerCase()) throw corrupted("its SHA-256 doesn't match the release's")
}

// What a called-off install throws, and the only error installUpdate reports as a cancel.
const cancelled = () => Object.assign(new Error('The update was cancelled.'), { name: 'AbortError' })

// The download step, the one the screen's Cancel reaches: fetching the installer and checking
// it. Once the last chunk is in, the request is over and aborting it does nothing, so a Cancel
// pressed at 100% used to be ignored and the install carried on. It's checked here when the
// step settles instead, and wins over however the step ended: the install stops either way.
async function download(update, dest, onDownload, signal) {
  try {
    await downloadInPieces(update.downloadUrl, dest, onDownload, signal)
    await verifyDownload(dest, update)
  } catch (err) {
    if (!signal.aborted) throw err
  } finally {
    abortDownload = null
  }
  if (signal.aborted) throw cancelled()
}

// The detached script that, once this process exits, swaps the new app over the old one
// and relaunches. Backs up the old bundle and rolls back if the move fails.
function swapScript({ pid, newApp, target, staging, tmpRoot }) {
  const q = (s) => `'${String(s).replace(/'/g, `'\\''`)}'`
  return `#!/bin/bash
PID=${pid}
NEW=${q(newApp)}
TARGET=${q(target)}
STAGING=${q(staging)}
TMP=${q(tmpRoot)}
# A patched app is a copy of the installed one, quarantine mark included.
xattr -dr com.apple.quarantine "$NEW" 2>/dev/null || true
# wait (up to ~60s) for the running app to exit
for i in $(seq 1 600); do kill -0 "$PID" 2>/dev/null || break; sleep 0.1; done
BACKUP=""
if [ -d "$NEW" ]; then
  BACKUP="$TARGET.old-$$"
  if mv "$TARGET" "$BACKUP" 2>/dev/null; then
    if ! mv "$NEW" "$TARGET" 2>/dev/null; then
      mv "$BACKUP" "$TARGET" 2>/dev/null && BACKUP=""
    fi
  else
    BACKUP=""
  fi
fi
# Reopen first, then clean up. macOS can refuse to open an app it still thinks is running, for
# a moment after its process has gone.
for i in $(seq 1 10); do open "$TARGET" 2>/dev/null && break; sleep 0.5; done
[ -n "$BACKUP" ] && [ -d "$TARGET" ] && rm -rf "$BACKUP" 2>/dev/null
rm -rf "$STAGING" 2>/dev/null || true
rm -rf "$TMP" 2>/dev/null || true
`
}

// Downloads the update and hands over to whatever swaps it in, reporting each step to the
// window's update screen. Resolves { ok: true } once the app is on its way out to restart,
// or { ok: false, reason } while it's still running: 'cancelled', 'failed', 'busy', or
// 'manual' when this build can only open the download.
async function installUpdate(update) {
  // Nor while the app quits: a notification clicked meanwhile would start one the quit
  // wouldn't wait for.
  if (installing || app.isQuitting) return { ok: false, reason: 'busy' }
  if (!canSelfUpdate() || !update || !update.hasInstaller) {
    shell.openExternal(update ? update.downloadUrl : RELEASES_PAGE)
    return { ok: false, reason: 'manual' }
  }

  installing = true
  let settle
  installRun = new Promise((resolve) => { settle = resolve })
  const tmpRoot = fs.mkdtempSync(path.join(os.tmpdir(), 'olisar-upd-'))
  const ctrl = new AbortController()
  abortDownload = abortInstall = () => ctrl.abort()
  report({
    phase: 'download', steps: STEPS, version: update.version,
    current: displayVersion(app.getVersion()), received: 0, total: 0,
  })
  // Started from the tray or a notification, the window may be hidden. The update is about to
  // take the app down, so it comes forward to say so.
  showWindow()
  const onDownload = (received, total) => {
    if (total) setProgress(received / total)
    step('download', { received, total })
  }
  try {
    setProgress(0)
    if (process.platform === 'win32') await _applyWindows(update, tmpRoot, onDownload, ctrl.signal)
    else await _applyMac(update, tmpRoot, onDownload, ctrl.signal)
    step('restart')
    setProgress(-1)
    app.isQuitting = true
    app.quit() // the backend is already down; the installer/script then swaps + relaunches
    return { ok: true }
  } catch (err) {
    installing = false
    abortDownload = abortInstall = null
    setProgress(-1)
    try { fs.rmSync(tmpRoot, { recursive: true, force: true }) } catch { /* ignore */ }
    // Only a cancel is a cancel. A step that fails after the download is a failure, even if a
    // Cancel was pressed along the way.
    if (err && err.name === 'AbortError') { report(null); return { ok: false, reason: 'cancelled' } }
    step('failed', {
      failedAt: progress ? progress.phase : 'download',
      error: describeFailure(err, progress ? progress.phase : 'download'),
      downloadUrl: update.downloadUrl,
    })
    showWindow()
    return { ok: false, reason: 'failed' }
  } finally {
    settle()
  }
}

// Every bot runs from the backend binary an update replaces, and each takes a moment to sign
// out of Discord. The window stays up meanwhile, on the screen's "Shut down" step.
async function shutDown() {
  step('shutdown')
  setProgress(2)
  await stopBackend()
}

// Windows: download the NSIS installer and run it. electron-builder's installer closes the
// running app, installs over it, and relaunches. The temp file is left in place because the
// installer executes from it; a later launch clears it (cleanUpLeftovers).
async function _applyWindows(update, tmpRoot, onDownload, signal) {
  const installer = path.join(tmpRoot, 'OlisarSetup.exe')
  await download(update, installer, onDownload, signal)
  // Let every bot go first, or Windows holds the files the installer is replacing open.
  await shutDown()
  spawn(installer, [], { detached: true, stdio: 'ignore' }).unref()
}

// Build the new app in `staging` from the installed one and what the release changed, and return
// its path. This is the download step: Cancel and a quit both stop it through `signal`. Throws
// when the install can't be patched, and _applyMac takes the .dmg instead.
async function patchApp(update, appPath, staging, onDownload, signal) {
  const check = () => { if (signal.aborted) throw cancelled() }
  const agent = new https.Agent({ keepAlive: true, maxSockets: LANES })
  const read = async (url, start, end, onBytes = () => {}, origin = url) => {
    const out = Buffer.allocUnsafe(end - start)
    await readRange(url, start, end, (bytes, at) => { bytes.copy(out, at - start); onBytes(bytes.length) }, { agent, signal, origin })
    return out
  }
  try {
    const { listUrl, listSize, listDigest, packUrl } = update.delta
    const gz = await read(listUrl, 0, listSize)
    if (`sha256:${crypto.createHash('sha256').update(gz).digest('hex')}` !== listDigest.toLowerCase()) throw new Error("the patch list doesn't match the release's")
    const list = delta.parseList(gz)
    if (displayVersion(list.version) !== update.version) throw new Error(`the patch is for ${list.version}`)

    // Not named .app until it's whole. -c shares the installed app's blocks until they change.
    fs.mkdirSync(staging, { recursive: true })
    const dir = path.join(staging, 'patched')
    await execFileP('cp', ['-cR', appPath, dir], signal)
    let pack = null
    let total = 0
    let got = 0
    await delta.applyDelta({
      dir, list, check, lanes: LANES,
      onPlan: (bytes) => { total = bytes },
      fetchRange: async (start, end) => {
        // The redirect is followed once, and every range then asks the address it led to.
        pack = pack || openRange(packUrl, start, start + 1, { agent, signal })
          .then(({ res, url }) => { res.resume(); return url })
          .catch((err) => { if (signal.aborted) throw err; return packUrl }) // readRange retries from there
        return read(await pack, start, end, (n) => { got += n; onDownload(got, total) }, packUrl)
      },
    })
    const newApp = path.join(staging, 'Olisar.app')
    fs.renameSync(dir, newApp)
    await execFileP('codesign', ['--verify', newApp], signal)
    check()
    return newApp
  } finally {
    agent.destroy()
  }
}

// Download the .dmg and copy the new app out of it into `staging`. Copying out of the mounted
// image preserves the app's signature and stapled notarization ticket, so the swapped-in bundle
// is as valid as the one a user would have dragged across by hand.
async function unpackDmg(update, tmpRoot, staging, onDownload, signal) {
  const dmgPath = path.join(tmpRoot, 'Olisar.dmg')
  const mountPoint = path.join(tmpRoot, 'mnt')
  let mounted = false
  try {
    await download(update, dmgPath, onDownload, signal)
    step('unpack')
    setProgress(2) // indeterminate while we swap
    fs.mkdirSync(mountPoint, { recursive: true })
    // A quit (abandonInstall) can still call the install off here. hdiutil is left to finish
    // either way, since one killed mid-attach can leave the image mounted with nothing to say
    // so; the copy, the long part, is killed outright. `signal` is checked after each.
    await execFileP('hdiutil', ['attach', dmgPath, '-nobrowse', '-noverify', '-mountpoint', mountPoint])
    mounted = true
    if (signal.aborted) throw cancelled()
    const srcApp = path.join(mountPoint, 'Olisar.app')
    if (!fs.existsSync(srcApp)) throw plain("The downloaded update doesn't contain Olisar.app.")
    fs.mkdirSync(staging, { recursive: true })
    await execFileP('cp', ['-R', srcApp, staging], signal) // staging/Olisar.app
    await execFileP('hdiutil', ['detach', mountPoint, '-force']).catch(() => {})
    mounted = false
    if (signal.aborted) throw cancelled()
    const newApp = path.join(staging, 'Olisar.app')
    if (!fs.existsSync(newApp)) throw plain("Couldn't copy the new version into place.")
    return newApp
  } catch (err) {
    if (mounted) { try { await execFileP('hdiutil', ['detach', mountPoint, '-force']) } catch { /* ignore */ } }
    throw err
  }
}

// macOS: put the new app in a staging directory beside the installed one, from a patch when the
// release has one and from its .dmg otherwise, then hand a detached script the swap + relaunch.
async function _applyMac(update, tmpRoot, onDownload, signal) {
  const appPath = currentAppPath()
  if (!appPath) throw plain("Couldn't find where Olisar is installed.")
  const staging = path.join(path.dirname(appPath), `.olisar-update-${Date.now()}`)
  try {
    let newApp = null
    if (update.delta) {
      try {
        newApp = await patchApp(update, appPath, staging, onDownload, signal)
        abortDownload = null
        step('unpack')
      } catch (err) {
        if (signal.aborted) throw cancelled()
        console.warn(`[olisar] couldn't patch the installed app, downloading all of the update: ${err.message}`)
        fs.rmSync(staging, { recursive: true, force: true })
        step('download', { received: 0, total: 0 })
      }
    }
    if (!newApp) newApp = await unpackDmg(update, tmpRoot, staging, onDownload, signal)
    // From here the install is committed: the script is started, and shutDown moves the screen
    // to its "Shut down" step before anything else can run, so a quit no longer calls it off.
    const scriptPath = path.join(tmpRoot, 'swap.sh')
    fs.writeFileSync(scriptPath, swapScript({ pid: process.pid, newApp, target: appPath, staging, tmpRoot }), { mode: 0o755 })
    spawn('/bin/bash', [scriptPath], { detached: true, stdio: 'ignore' }).unref()
  } catch (err) {
    try { fs.rmSync(staging, { recursive: true, force: true }) } catch { /* ignore */ }
    throw err
  }
  // The script waits for this process to exit before it swaps, so the bots can take their time.
  await shutDown()
}

// ── leftovers ───────────────────────────────────────────────────────────────
// An install that fails or is called off removes its temp dir (olisar-upd-*: the download and,
// on macOS, the disk image's mount point) and the staged copy of the new app (.olisar-update-*
// next to this one), and on macOS the swap script removes both once it's done. One cut off by
// a crash, a force quit or a power cut leaves them, the image possibly still mounted, and on
// Windows the installer runs from the temp dir, so it stays too. main.js calls this at launch
// to clear them. Anything newer than STALE_MS is left alone, since a swap script or installer
// that's still running owns it; nothing else can be mid-install, as only one Olisar runs at a time.
const STALE_MS = 10 * 60 * 1000

// A mount point is on a different device from the directory that holds it.
function isMountPoint(dir) {
  try { return fs.statSync(dir).dev !== fs.statSync(path.dirname(dir)).dev } catch { return false }
}

async function cleanUpLeftovers() {
  const found = []
  const collect = (parent, prefix) => {
    let names = []
    try { names = fs.readdirSync(parent) } catch { return }
    for (const name of names) if (name.startsWith(prefix)) found.push(path.join(parent, name))
  }
  collect(os.tmpdir(), 'olisar-upd-')
  const appPath = currentAppPath()
  if (appPath) collect(path.dirname(appPath), '.olisar-update-')
  const cutoff = Date.now() - STALE_MS
  for (const dir of found) {
    try { if (fs.statSync(dir).mtimeMs > cutoff) continue } catch { continue }
    const mnt = path.join(dir, 'mnt')
    if (isMountPoint(mnt)) {
      try { await execFileP('hdiutil', ['detach', mnt, '-force']) } catch { /* checked below */ }
      if (isMountPoint(mnt)) continue // never delete into a mounted image; next launch tries again
    }
    try { fs.rmSync(dir, { recursive: true, force: true }) } catch { /* next launch tries again */ }
  }
}

module.exports = {
  init, checkForUpdates, getAvailableUpdate, openDownload, installUpdate, isInstalling, canSelfUpdate, displayVersion,
  isNewer, isBeta, getProgress, isCommitted, cancelInstall, abandonInstall, dismissFailure, cleanUpLeftovers,
}
// Exported for unit tests only.
module.exports._internal = { isNewer, parseVersion, pickRelease, assetForPlatform, swapScript, currentAppPath, downloadFile, verifyDownload, describeFailure, getJson, deltaForPlatform, downloadInPieces, openRange, readRange, patchApp }
