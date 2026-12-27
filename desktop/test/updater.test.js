// The desktop updater: patching the installed app, downloading in pieces, and falling back.
//
// Run:  cd desktop && npm test
//
// Electron is stubbed, "GitHub" is a server on loopback, and the apps are small directories.
// The tests that install need macOS (cp -c, codesign, hdiutil).

const test = require('node:test')
const assert = require('node:assert')
const fs = require('fs')
const os = require('os')
const path = require('path')
const http = require('http')
const https = require('https')
const zlib = require('zlib')
const crypto = require('crypto')
const Module = require('module')
const { execFileSync } = require('child_process')

const electron = {
  app: { isPackaged: true, isQuitting: false, getVersion: () => '2.1.0', getPath: () => os.tmpdir(), quit() {} },
  dialog: {}, shell: {}, Notification: {},
}
const load = Module._load
Module._load = (name, ...rest) => (name === 'electron' ? electron : load(name, ...rest))
// updater.js only speaks https; send it to the loopback server.
const agents = new Map()
https.get = (url, { agent, ...opts }, cb) => {
  if (agent && !agents.has(agent)) agents.set(agent, new http.Agent({ keepAlive: true, maxSockets: 8 }))
  return http.get(url, { ...opts, agent: agent && agents.get(agent) }, cb)
}
const updater = require('../updater')
const delta = require('../delta')
const { getJson, downloadInPieces, deltaForPlatform } = updater._internal

const mac = { skip: process.platform !== 'darwin' && 'needs macOS' }
const sha = (b) => crypto.createHash('sha256').update(b).digest('hex')
const live = () => new AbortController().signal

function tmp(t) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'olisar-test-'))
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }))
  return dir
}

// Serves `files` ({ name: Buffer }) with ranges. `before(req, res, n)` can answer instead.
async function serve(t, files, before = () => false) {
  const seen = { requests: 0, bytes: 0 }
  const server = http.createServer((req, res) => {
    seen.requests++
    if (before(req, res, seen.requests)) return
    const body = files[path.basename(req.url)]
    if (!body) { res.writeHead(404); return res.end() }
    const m = /^bytes=(\d+)-(\d+)$/.exec(req.headers.range || '')
    const part = m ? body.subarray(+m[1], +m[2] + 1) : body
    seen.bytes += part.length
    res.writeHead(m ? 206 : 200, { 'Content-Length': part.length, ...(m && { 'Content-Range': `bytes ${m[1]}-${+m[1] + part.length - 1}/${body.length}` }) })
    res.end(part)
  })
  await new Promise((r) => server.listen(0, '127.0.0.1', r))
  t.after(() => { server.closeAllConnections(); server.close() })
  return { url: `http://127.0.0.1:${server.address().port}/`, seen }
}

function writeApp(dir, files, links = {}) {
  for (const [name, body] of Object.entries(files)) {
    fs.mkdirSync(path.dirname(path.join(dir, name)), { recursive: true })
    fs.writeFileSync(path.join(dir, name), body, { mode: name.includes('bin') ? 0o755 : 0o644 })
  }
  for (const [name, target] of Object.entries(links)) fs.symlinkSync(target, path.join(dir, name))
}

// Everything about a tree that an update has to get right.
function snapshot(root) {
  const out = {}
  const visit = (rel) => {
    for (const name of fs.readdirSync(path.join(root, rel))) {
      const p = path.join(rel, name)
      const st = fs.lstatSync(path.join(root, p))
      if (st.isSymbolicLink()) out[p] = `-> ${fs.readlinkSync(path.join(root, p))}`
      else if (st.isDirectory()) { out[p] = `dir ${st.mode & 0o777}`; visit(p) }
      else out[p] = `${st.mode & 0o777} ${sha(fs.readFileSync(path.join(root, p)))}`
    }
  }
  visit('')
  return out
}

const big = crypto.randomBytes(3_000_000)
const OLD = {
  'Contents/bin/backend': big,
  'Contents/same.txt': 'same',
  'Contents/gone/old.txt': 'dropped by the new version',
  'Contents/becomes-dir': 'a file',
  'Contents/becomes-link/x': 'a directory',
  'Contents/moved-from': crypto.randomBytes(200_000),
  'Contents/empty': '',
}
const NEW = {
  // Something inserted near the start, which shifts everything after it.
  'Contents/bin/backend': Buffer.concat([big.subarray(0, 100_000), Buffer.from('inserted'), big.subarray(100_000)]),
  'Contents/same.txt': 'same',
  'Contents/becomes-dir/file': 'now a directory',
  'Contents/moved-to': OLD['Contents/moved-from'],
  'Contents/empty': '',
  'Contents/new.txt': 'new',
}

async function release(t, { oldFiles = OLD, newFiles = NEW } = {}) {
  const dir = tmp(t)
  const [from, to] = [path.join(dir, 'from'), path.join(dir, 'to')]
  writeApp(from, oldFiles, { 'Contents/link': 'same.txt' })
  writeApp(to, newFiles, { 'Contents/link': 'new.txt', 'Contents/becomes-link': 'same.txt' })
  const list = await delta.makeDelta(to, '2.2.0', path.join(dir, 'pack'))
  return { dir, from, to, list, pack: fs.readFileSync(path.join(dir, 'pack')) }
}

const patch = (r, fetchRange) => delta.applyDelta({
  dir: r.from, list: delta.parseList(zlib.gzipSync(JSON.stringify(r.list))),
  fetchRange: fetchRange || (async (a, b) => r.pack.subarray(a, b)),
})

test('a patched app is exactly the new one', async (t) => {
  const r = await release(t)
  let bytes = 0
  await patch(r, async (a, b) => { bytes += b - a; return r.pack.subarray(a, b) })
  assert.deepStrictEqual(snapshot(r.from), snapshot(r.to))
  assert.ok(bytes < 300_000, `${bytes} bytes for an insertion of 8`)
})

test('an app that is already the new version downloads nothing', async (t) => {
  const r = await release(t, { oldFiles: NEW })
  fs.unlinkSync(path.join(r.from, 'Contents/link'))
  await patch(r, async () => assert.fail('asked for bytes'))
  assert.deepStrictEqual(snapshot(r.from), snapshot(r.to))
})

test('an installed app someone changed still comes out right', async (t) => {
  const r = await release(t)
  fs.writeFileSync(path.join(r.from, 'Contents/same.txt'), 'SAME')
  fs.writeFileSync(path.join(r.from, 'Contents/extra'), 'left by something else')
  fs.chmodSync(path.join(r.from, 'Contents/empty'), 0o777)
  await patch(r)
  assert.deepStrictEqual(snapshot(r.from), snapshot(r.to))
})

test('damaged or short pack data is refused', async (t) => {
  const r = await release(t)
  await assert.rejects(patch(r, async (a, b) => { const c = Buffer.from(r.pack.subarray(a, b)); c[c.length >> 1] ^= 1; return c }))
  const again = await release(t)
  await assert.rejects(patch(again, async (a, b) => again.pack.subarray(a, b - 1)), /short read/)
})

test('a list that reaches outside the app is refused', () => {
  const list = (entries) => zlib.gzipSync(JSON.stringify({ format: 1, version: '2.2.0', entries, chunks: [] }))
  const file = (p) => ({ type: 'f', path: p, mode: 420, size: 0, sha256: sha(''), runs: [] })
  for (const entries of [
    [file('../x')], [file('/etc/x')], [file('a/../../x')], [file('')], [file('a//b')],
    [file('no-such-dir/x')], [{ type: 'l', path: 'a', target: '/etc' }, file('a/x')], [file('x'), file('x')],
  ]) assert.throws(() => delta.parseList(list(entries)), /bad path/, JSON.stringify(entries))
  assert.throws(() => delta.parseList(zlib.gzipSync('{"format":2,"entries":[],"chunks":[]}')), /unknown delta format/)
})

test('ranges cover every wanted chunk and stay small', () => {
  const chunks = Array.from({ length: 5000 }, (_, i) => [`c${i}`, 1, 1000 + (i % 7)])
  const wanted = chunks.map((_, i) => i).filter((i) => i % 50 < 9 || i > 3000)
  const at = []; let o = 0; for (const c of chunks) { at.push(o); o += c[2] }
  const ranges = delta.planRanges(chunks, wanted)
  assert.deepStrictEqual(ranges.flatMap((r) => r.chunks.map(([n]) => n)), wanted)
  for (const r of ranges) {
    assert.ok(r.end - r.start <= 2 * 1024 * 1024)
    for (const [n, start] of r.chunks) assert.ok(start === at[n] && start >= r.start && start + chunks[n][2] <= r.end)
  }
})

// ── downloading ─────────────────────────────────────────────────────────────

const blob = crypto.randomBytes(20_000_000)

test('a file downloaded in pieces is whole, and progress only goes up', async (t) => {
  const { url, seen } = await serve(t, { blob })
  const dest = path.join(tmp(t), 'out')
  const got = []
  await downloadInPieces(`${url}blob`, dest, (n, total) => { assert.strictEqual(total, blob.length); got.push(n) }, live())
  assert.strictEqual(sha(fs.readFileSync(dest)), sha(blob))
  assert.ok(seen.requests > 2)
  assert.deepStrictEqual(got, [...got].sort((a, b) => a - b))
  assert.strictEqual(got.at(-1), blob.length)
})

test('pieces that break off are picked up where they stopped', async (t) => {
  let cuts = 0
  const { url } = await serve(t, { blob }, (req, res, n) => {
    const m = /^bytes=(\d+)-(\d+)$/.exec(req.headers.range)
    if (n === 1 || cuts >= 3) return false
    cuts++
    const part = blob.subarray(+m[1], +m[2] + 1)
    res.writeHead(206, { 'Content-Length': part.length, 'Content-Range': `bytes ${m[1]}-${m[2]}/${blob.length}` })
    res.write(part.subarray(0, 500_000), () => res.destroy())
    return true
  })
  const dest = path.join(tmp(t), 'out')
  let last = 0
  await downloadInPieces(`${url}blob`, dest, (n) => { last = n }, live())
  assert.strictEqual(cuts, 3)
  assert.strictEqual(last, blob.length)
  assert.strictEqual(sha(fs.readFileSync(dest)), sha(blob))
})

test('a signed address that expires partway is asked for again', async (t) => {
  const body = crypto.randomBytes(40 * 1024 * 1024)
  let signed = 0
  let good = 0
  const { url } = await serve(t, { f: body }, (req, res) => {
    if (!req.url.startsWith('/signed-')) {
      res.writeHead(302, { Location: `${url}signed-${++signed}/f` })
      res.end()
      return true
    }
    // The first address serves the opening request and two pieces, then expires.
    if (req.url === '/signed-1/f' && ++good > 3) { res.writeHead(403); res.end(); return true }
    return false
  })
  const dest = path.join(tmp(t), 'f')
  await downloadInPieces(`${url}f`, dest, null, live())
  assert.ok(signed > 1)
  assert.strictEqual(sha(fs.readFileSync(dest)), sha(body))
})

test('a server without ranges is downloaded from the old way', async (t) => {
  const { url } = await serve(t, { blob }, (req, res) => { res.writeHead(200, { 'Content-Length': blob.length }); res.end(blob); return true })
  const dest = path.join(tmp(t), 'out')
  await downloadInPieces(`${url}blob`, dest, null, live())
  assert.strictEqual(sha(fs.readFileSync(dest)), sha(blob))
})

test('a missing file says so, and a cancel stops and cleans up', async (t) => {
  const { url } = await serve(t, { blob })
  const dest = path.join(tmp(t), 'out')
  await assert.rejects(downloadInPieces(`${url}nope`, dest, null, live()), { status: 404 })
  const ctrl = new AbortController()
  await assert.rejects(downloadInPieces(`${url}blob`, dest, () => ctrl.abort(), ctrl.signal), { name: 'AbortError' })
  assert.ok(!fs.existsSync(dest))
})

test('an unchanged release list is not downloaded twice', async (t) => {
  let sent = 0
  const { url } = await serve(t, {}, (req, res) => {
    if (req.headers['if-none-match'] === '"v1"') { res.writeHead(304); res.end(); return true }
    sent++
    res.writeHead(200, { ETag: '"v1"', 'Content-Encoding': 'gzip' })
    res.end(zlib.gzipSync('[{"tag_name":"v2.2"}]'))
    return true
  })
  for (let i = 0; i < 3; i++) assert.deepStrictEqual(await getJson(`${url}releases`), [{ tag_name: 'v2.2' }])
  assert.strictEqual(sent, 1)
})

test('a release is only patched from files GitHub vouches for', mac, () => {
  const arch = process.arch === 'arm64' ? 'arm64' : 'x64'
  const list = { name: `Olisar-2.2.0-${arch}.delta.json.gz`, size: 5, digest: `sha256:${'a'.repeat(64)}`, browser_download_url: 'L' }
  const pack = { name: `Olisar-2.2.0-${arch}.delta.pack`, browser_download_url: 'P' }
  assert.deepStrictEqual(deltaForPlatform({ assets: [pack, list] }), { listUrl: 'L', listSize: 5, listDigest: list.digest, packUrl: 'P' })
  assert.strictEqual(deltaForPlatform({ assets: [list] }), null)
  assert.strictEqual(deltaForPlatform({ assets: [pack, { ...list, digest: null }] }), null)
  assert.strictEqual(deltaForPlatform({ assets: [pack, { ...list, name: 'Olisar-2.2.0-other.delta.json.gz' }] }), null)
})

// ── the whole install ───────────────────────────────────────────────────────

// A real, ad-hoc signed bundle, since the updater asks codesign about what it built.
function signedApp(dir, body) {
  const app = path.join(dir, 'Olisar.app')
  fs.mkdirSync(path.join(app, 'Contents/MacOS'), { recursive: true })
  fs.mkdirSync(path.join(app, 'Contents/Resources'), { recursive: true })
  fs.copyFileSync('/usr/bin/true', path.join(app, 'Contents/MacOS/Olisar'))
  fs.writeFileSync(path.join(app, 'Contents/Info.plist'), '<?xml version="1.0"?><plist version="1.0"><dict><key>CFBundleExecutable</key><string>Olisar</string><key>CFBundleIdentifier</key><string>test.olisar</string><key>CFBundlePackageType</key><string>APPL</string></dict></plist>')
  fs.writeFileSync(path.join(app, 'Contents/Resources/data'), body)
  execFileSync('codesign', ['--force', '--sign', '-', app], { stdio: 'ignore' })
  return app
}

async function install(t, { tamper = () => {}, before, during } = {}) {
  const dir = tmp(t)
  const apps = path.join(dir, 'Applications'); const next = path.join(dir, 'next'); const bin = path.join(dir, 'bin')
  for (const d of [apps, next, bin, path.join(dir, 'tmp')]) fs.mkdirSync(d)
  const installed = signedApp(apps, big)
  signedApp(next, NEW['Contents/bin/backend'])
  execFileSync('hdiutil', ['create', '-srcfolder', next, '-format', 'UDZO', '-volname', 'Olisar', path.join(dir, 'o.dmg')], { stdio: 'ignore' })
  const list = await delta.makeDelta(path.join(next, 'Olisar.app'), '2.2.0', path.join(dir, 'pack'))
  const files = { dmg: fs.readFileSync(path.join(dir, 'o.dmg')), pack: fs.readFileSync(path.join(dir, 'pack')), list: zlib.gzipSync(JSON.stringify(list)) }
  const update = {
    version: '2.2', hasInstaller: true, size: files.dmg.length, digest: `sha256:${sha(files.dmg)}`,
    delta: { listSize: files.list.length, listDigest: `sha256:${sha(files.list)}` },
  }
  tamper(files, update)
  const asked = []
  const { url } = await serve(t, files, (req, res, n) => { asked.push(path.basename(req.url)); return before ? before(req, res, n) : false })
  Object.assign(update, { downloadUrl: `${url}dmg` })
  if (update.delta) Object.assign(update.delta, { listUrl: `${url}list`, packUrl: `${url}pack` })

  // The swap script relaunches with `open`; here that only leaves a note.
  const opened = path.join(dir, 'opened')
  fs.writeFileSync(path.join(bin, 'open'), `#!/bin/bash\n[ -d "$1" ] && echo "$1" > '${opened}'\n`, { mode: 0o755 })
  const was = { exec: process.execPath, path: process.env.PATH, tmp: process.env.TMPDIR, kill: 0 }
  Object.defineProperty(process, 'execPath', { value: path.join(installed, 'Contents/MacOS/Olisar'), configurable: true, writable: true })
  process.env.PATH = `${bin}:${was.path}`
  process.env.TMPDIR = path.join(dir, 'tmp')
  t.after(() => { process.execPath = was.exec; process.env.PATH = was.path; process.env.TMPDIR = was.tmp })
  const phases = []
  updater.init({ getMainWindow: () => ({
    isDestroyed: () => false, setProgressBar() {},
    webContents: { send: (_, p) => { if (p && phases.at(-1) !== p.phase) phases.push(p.phase); if (during) during(p) } },
  }), showWindow() {}, stopBackend: async () => {} })
  electron.app.isQuitting = false
  const result = await updater.installUpdate(update)
  return { dir, apps, installed, next: path.join(next, 'Olisar.app'), result, phases, asked, opened }
}

// Each install that commits leaves updater.js waiting to quit, so those run in a process of
// their own (below). These two don't commit.
test('cancelling a patch leaves the installed app alone', mac, async (t) => {
  let r = null
  r = await install(t, { before: (req) => { if (req.url.endsWith('pack')) updater.cancelInstall(); return false } })
  assert.deepStrictEqual(r.result, { ok: false, reason: 'cancelled' })
  assert.deepStrictEqual(fs.readdirSync(r.apps), ['Olisar.app'])
  assert.deepStrictEqual(fs.readdirSync(path.join(r.dir, 'tmp')), [])
  assert.strictEqual(sha(fs.readFileSync(path.join(r.installed, 'Contents/Resources/data'))), sha(big))
  assert.ok(!r.asked.includes('dmg'), 'a cancel must not start the full download')
})

test('with neither a patch nor a .dmg to be had, the install fails and cleans up', mac, async (t) => {
  const r = await install(t, { tamper: (files) => { files.pack = Buffer.alloc(files.pack.length); delete files.dmg } })
  assert.strictEqual(r.result.reason, 'failed')
  assert.match(updater.getProgress().error, /isn't on GitHub anymore/)
  updater.dismissFailure()
  assert.deepStrictEqual(fs.readdirSync(r.apps), ['Olisar.app'])
  assert.deepStrictEqual(fs.readdirSync(path.join(r.dir, 'tmp')), [])
})

const CASES = {
  patch: {},
  'bad-pack': { tamper: (files) => { files.pack = Buffer.alloc(files.pack.length) } },
  'bad-list': { tamper: (files) => { files.list = Buffer.from(files.list); files.list[40] ^= 1 } },
  'wrong-version': { tamper: (_, update) => { update.version = '2.3' } },
  // The first request for the pack is dropped. That's retried, not a reason to give up on it.
  'dropped-pack': { before: (() => { let hit = false; return (req) => { if (hit || !req.url.endsWith('/pack')) return false; hit = true; req.socket.destroy(); return true } })() },
  'no-patch': { tamper: (_, update) => { update.delta = null } },
}

if (process.env.OLISAR_INSTALL_CASE) {
  test('install', async (t) => {
    const keep = []
    const r = await install({ after: (fn) => keep.push(fn) }, CASES[process.env.OLISAR_INSTALL_CASE])
    fs.writeFileSync(process.env.OLISAR_INSTALL_OUT, JSON.stringify(r))
    process.exit(0) // the swap script waits for this
  })
} else {
  for (const name of Object.keys(CASES)) {
    test(`installing: ${name}`, mac, async (t) => {
      const out = path.join(tmp(t), 'result.json')
      const env = { ...process.env, OLISAR_INSTALL_CASE: name, OLISAR_INSTALL_OUT: out }
      delete env.NODE_TEST_CONTEXT
      execFileSync(process.execPath, ['--test-name-pattern', '^install$', __filename], { env, stdio: 'pipe' })
      const r = JSON.parse(fs.readFileSync(out))
      t.after(() => fs.rmSync(r.dir, { recursive: true, force: true }))
      assert.deepStrictEqual(r.result, { ok: true })
      assert.deepStrictEqual(r.phases, ['download', 'unpack', 'shutdown', 'restart'])
      assert.strictEqual(r.asked.includes('dmg'), !['patch', 'dropped-pack'].includes(name))
      for (let i = 0; i < 100 && (fs.readdirSync(path.join(r.dir, 'tmp')).length || !fs.existsSync(r.opened)); i++) await new Promise((x) => setTimeout(x, 100))
      assert.strictEqual(fs.readFileSync(r.opened, 'utf8').trim(), r.installed)
      assert.deepStrictEqual(snapshot(r.installed), snapshot(r.next))
      assert.deepStrictEqual(fs.readdirSync(r.apps), ['Olisar.app'])
      assert.deepStrictEqual(fs.readdirSync(path.join(r.dir, 'tmp')), [])
      execFileSync('codesign', ['--verify', '--deep', '--strict', r.installed])
    })
  }
}
