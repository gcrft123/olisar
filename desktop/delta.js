// Patch updates for macOS: build the new Olisar.app out of the installed one, downloading only
// what changed.
//
// Consecutive releases are nearly the same bytes (Electron and the Python packages rarely
// change), but a .dmg is compressed as a whole, so none of that shows and every update used to
// download all of it. Each release therefore also carries two files, made from its finished
// .dmg by build/make-delta.js:
//
//   Olisar-<version>-arm64.delta.json.gz   every file in the app: path, mode, SHA-256, chunks
//   Olisar-<version>-arm64.delta.pack      those chunks, each compressed, one after another
//
// The updater clones the installed app (copy-on-write on APFS, so it takes no space), keeps
// every file that already matches, and rebuilds the rest from chunks it has plus byte ranges of
// the pack. Files are cut where their content says to (`cut`), not at fixed offsets, so an
// insertion early in the backend's archive doesn't shift every chunk after it.
//
// The list is trusted the way the .dmg is: its SHA-256 has to be the one GitHub has for the
// release's asset. It covers every byte of the app, and each file is hashed after it's built.
// Anything that doesn't fit throws, and updater.js downloads the .dmg instead.
//
// What isn't carried over is the extended attributes codesign leaves on files that aren't
// executables. The bundle's seal doesn't cover them, and it verifies without them.

const fs = require('fs')
const path = require('path')
const crypto = require('crypto')
const zlib = require('zlib')
const { promisify } = require('util')

const FORMAT = 1
const MIN = 8 * 1024
const MAX = 256 * 1024
const CUT_BITS = 15          // a cut every 32 KB on average, past MIN
const READ = 4 * 1024 * 1024 // how much is read, hashed or cut before letting anything else run

const inflate = promisify(zlib.inflateRaw)

// ── chunks ──────────────────────────────────────────────────────────────────

// A fixed random number per byte value. Both sides have to cut alike: changing this, or the
// sizes above, needs a new FORMAT.
const GEAR = new Uint32Array(256)
for (let i = 0; i < 256; i++) GEAR[i] = crypto.createHash('md5').update(`olisar-${i}`).digest().readUInt32LE(0)
const CUT_MASK = (((1 << CUT_BITS) - 1) << (32 - CUT_BITS)) >>> 0

// Where the chunk starting at `start` ends. `buf` has to hold MAX bytes from there, or the
// rest of the file.
function cut(buf, start) {
  const end = Math.min(start + MAX, buf.length)
  let h = 0
  for (let i = Math.min(start + MIN, end); i < end; i++) {
    h = ((h << 1) + GEAR[buf[i]]) >>> 0
    if ((h & CUT_MASK) === 0) return i + 1
  }
  return end
}

const chunkId = (buf) => crypto.createHash('sha256').update(buf).digest('base64url').slice(0, 22)

// Calls `each(chunk, offset)` for every chunk of a file, one at a time.
async function eachChunk(file, each) {
  const fh = await fs.promises.open(file, 'r')
  try {
    let held = Buffer.alloc(0)
    let at = 0 // held[0]'s offset in the file
    for (;;) {
      const next = Buffer.allocUnsafe(READ)
      const { bytesRead } = await fh.read(next, 0, READ, at + held.length)
      const buf = Buffer.concat([held, next.subarray(0, bytesRead)])
      const last = bytesRead === 0
      let start = 0
      while (start < buf.length && (last || buf.length - start >= MAX)) {
        const end = cut(buf, start)
        const busy = each(buf.subarray(start, end), at + start)
        if (busy) await busy
        start = end
      }
      held = buf.subarray(start)
      at += start
      if (last) return
    }
  } finally {
    await fh.close()
  }
}

async function hashFile(file) {
  const hash = crypto.createHash('sha256')
  const fh = await fs.promises.open(file, 'r')
  try {
    const { size } = await fh.stat()
    const buf = Buffer.allocUnsafe(Math.max(1, Math.min(size, READ)))
    for (;;) {
      const { bytesRead } = await fh.read(buf, 0, buf.length)
      if (!bytesRead) break
      hash.update(buf.subarray(0, bytesRead))
    }
  } finally {
    await fh.close()
  }
  return hash.digest('hex')
}

// Run `work` over `items`, `limit` at a time. Stops handing out items after a failure, and
// waits for what's running, so nothing is still writing when it rejects.
async function pooled(items, limit, work) {
  let next = 0
  let failure = null
  const lane = async () => {
    while (!failure && next < items.length) {
      const item = items[next++]
      try { await work(item) } catch (err) { failure = failure || err }
    }
  }
  await Promise.all(Array.from({ length: Math.min(limit, items.length) }, lane))
  if (failure) throw failure
}

// Everything under `root` but `root` itself, parents first: { type, path, mode, target? }.
async function walk(root) {
  const out = []
  const visit = async (rel) => {
    const names = (await fs.promises.readdir(path.join(root, rel))).sort()
    for (const name of names) {
      const p = rel ? `${rel}/${name}` : name
      const st = await fs.promises.lstat(path.join(root, p))
      if (st.isSymbolicLink()) out.push({ type: 'l', path: p, target: await fs.promises.readlink(path.join(root, p)) })
      else if (st.isDirectory()) { out.push({ type: 'd', path: p, mode: st.mode & 0o777 }); await visit(p) }
      else if (st.isFile()) out.push({ type: 'f', path: p, mode: st.mode & 0o777, size: st.size })
      else throw new Error(`${p} isn't a file, a directory or a link`)
    }
  }
  await visit('')
  return out
}

// ── the release's side (build/make-delta.js) ────────────────────────────────

// Write the pack for `app` and return its list, ready to gzip.
async function makeDelta(app, version, packPath) {
  const entries = await walk(app)
  const chunks = []        // [id, bytes, bytes in the pack], in pack order
  const index = new Map()  // id -> position in `chunks`
  const pack = await fs.promises.open(packPath, 'w')
  try {
    for (const e of entries) {
      if (e.type !== 'f') continue
      e.sha256 = await hashFile(path.join(app, e.path))
      e.runs = [] // [first chunk, how many], since a file's chunks are mostly consecutive
      await eachChunk(path.join(app, e.path), async (chunk) => {
        const id = chunkId(chunk)
        let n = index.get(id)
        if (n === undefined) {
          const packed = zlib.deflateRawSync(chunk, { level: 9 })
          await pack.write(packed)
          n = chunks.length
          index.set(id, n)
          chunks.push([id, chunk.length, packed.length])
        }
        const run = e.runs[e.runs.length - 1]
        if (run && run[0] + run[1] === n) run[1]++
        else e.runs.push([n, 1])
      })
    }
  } finally {
    await pack.close()
  }
  return { format: FORMAT, version, entries, chunks }
}

// ── the installed app's side (updater.js) ───────────────────────────────────

function parseList(gz) {
  const list = JSON.parse(zlib.gunzipSync(gz, { maxOutputLength: 64 * 1024 * 1024 }).toString('utf8'))
  if (list.format !== FORMAT) throw new Error(`unknown delta format ${list.format}`)
  // Every path once, inside the app, under a directory the list has: never through a link.
  const dirs = new Set([''])
  const seen = new Set()
  for (const e of list.entries) {
    const names = String(e.path || '').split('/')
    const name = names.pop()
    if (!name || name === '.' || name === '..' || !dirs.has(names.join('/')) || seen.has(e.path)) {
      throw new Error(`bad path in the delta: ${e.path}`)
    }
    seen.add(e.path)
    if (e.type === 'd') dirs.add(e.path)
  }
  return list
}

// Byte ranges of the pack that cover `wanted` (chunk numbers, ascending). Neighbors are joined
// across small gaps, since a request costs more than a few unneeded bytes, and long runs are
// split so they can be fetched side by side.
const GAP = 32 * 1024
const PIECE = 2 * 1024 * 1024

function planRanges(chunks, wanted) {
  const at = []
  let offset = 0
  for (const [, , packed] of chunks) { at.push(offset); offset += packed }
  const ranges = []
  for (const n of wanted) {
    const start = at[n]
    const end = start + chunks[n][2]
    const last = ranges[ranges.length - 1]
    if (last && start - last.end <= GAP && end - last.start <= PIECE) {
      last.end = end
      last.chunks.push([n, start])
    } else ranges.push({ start, end, chunks: [[n, start]] })
  }
  return ranges
}

// Turn `dir`, a copy of the installed app, into the app `list` describes. `fetchRange(start,
// end)` resolves to those bytes of the pack; `onPlan(bytes)` says how many will be asked for.
async function applyDelta({ dir, list, fetchRange, onPlan = () => {}, lanes = 8, check = () => {} }) {
  const full = (p) => path.join(dir, p)
  const have = new Map((await walk(dir)).map((e) => [e.path, e]))
  const want = new Map(list.entries.map((e) => [e.path, e]))

  // Which files are already right. A file of another size can't be.
  const same = new Set()
  await pooled([...have.values()].filter((e) => e.type === 'f'), 8, async (e) => {
    const w = want.get(e.path)
    if (w && w.type === 'f' && w.size === e.size && (await hashFile(full(e.path))) === w.sha256) same.add(e.path)
  })
  check()

  const rebuild = list.entries.filter((e) => e.type === 'f' && !same.has(e.path))
  const spots = new Map() // chunk number -> where it goes: [entry, offset]
  for (const e of rebuild) {
    let offset = 0
    for (const [first, count] of e.runs) {
      for (let n = first; n < first + count; n++) {
        if (!spots.has(n)) spots.set(n, [])
        spots.get(n).push([e, offset])
        offset += list.chunks[n][1]
      }
    }
    if (offset !== e.size) throw new Error(`the delta's chunks don't add up to ${e.path}`)
  }

  // Rebuilt files are written beside the old ones, which are still being read from. Each starts
  // as a clone of its old copy, so what hasn't moved within the file needn't be written again.
  const PART = '.olisar-new'
  for (const e of list.entries) {
    if (e.type !== 'd') continue
    const h = have.get(e.path)
    if (h && h.type !== 'd') { await fs.promises.rm(full(e.path)); have.delete(e.path) }
    if (!h || h.type !== 'd') await fs.promises.mkdir(full(e.path))
  }
  const handles = new Map()
  try {
    for (const e of rebuild) {
      const part = full(e.path) + PART
      const old = have.get(e.path)
      if (old && old.type === 'f') {
        await fs.promises.copyFile(full(e.path), part, fs.constants.COPYFILE_EXCL | fs.constants.COPYFILE_FICLONE)
        await fs.promises.chmod(part, 0o600)
      }
      const fh = await fs.promises.open(part, old && old.type === 'f' ? 'r+' : 'wx', 0o600)
      handles.set(e, fh)
      await fh.truncate(e.size)
    }
    // Write chunk `n` everywhere it goes, except where `from` (a path and offset) already has it.
    const place = async (n, bytes, from = {}) => {
      for (const [e, offset] of spots.get(n)) {
        if (e.path === from.path && offset === from.offset) continue
        for (let done = 0; done < bytes.length;) {
          done += (await handles.get(e).write(bytes, done, bytes.length - done, offset + done)).bytesWritten
        }
      }
      spots.delete(n)
    }

    // What the old copies of the changed files, and the files the new version drops, still have.
    const byId = new Map()
    for (const n of spots.keys()) byId.set(list.chunks[n][0], n)
    for (const e of have.values()) {
      if (e.type !== 'f' || same.has(e.path) || !byId.size) continue
      await eachChunk(full(e.path), (chunk, offset) => {
        const id = chunkId(chunk)
        const n = byId.get(id)
        if (n === undefined) return
        byId.delete(id)
        return place(n, chunk, { path: e.path, offset })
      })
      check()
    }

    const ranges = planRanges(list.chunks, [...spots.keys()].sort((a, b) => a - b))
    onPlan(ranges.reduce((sum, r) => sum + r.end - r.start, 0))
    await pooled(ranges, lanes, async (r) => {
      const bytes = await fetchRange(r.start, r.end)
      if (bytes.length !== r.end - r.start) throw new Error('short read from the pack')
      for (const [n, start] of r.chunks) {
        const [id, size, packed] = list.chunks[n]
        const chunk = await inflate(bytes.subarray(start - r.start, start - r.start + packed), { maxOutputLength: size })
        if (chunkId(chunk) !== id) throw new Error('a chunk of the pack is corrupted')
        await place(n, chunk)
      }
    })
  } finally {
    for (const fh of handles.values()) await fh.close().catch(() => {})
  }
  check()

  // Drop what the new version doesn't have, then move the rebuilt files in.
  for (const e of have.values()) {
    const w = want.get(e.path)
    if (!w || w.type !== e.type) await fs.promises.rm(full(e.path), { recursive: true, force: true })
  }
  await pooled(rebuild, 8, async (e) => {
    if ((await hashFile(full(e.path) + PART)) !== e.sha256) throw new Error(`${e.path} came out wrong`)
    await fs.promises.rename(full(e.path) + PART, full(e.path))
  })
  const kept = new Map((await walk(dir)).map((e) => [e.path, e]))
  for (const e of list.entries) {
    const k = kept.get(e.path)
    if (e.type === 'l') {
      if (k && k.target === e.target) continue
      await fs.promises.rm(full(e.path), { force: true })
      await fs.promises.symlink(e.target, full(e.path))
    } else if (!k || k.mode !== e.mode) await fs.promises.chmod(full(e.path), e.mode)
  }
  // Nothing missing, nothing left over, and no change of kind.
  const final = new Map((await walk(dir)).map((e) => [e.path, e]))
  for (const e of list.entries) {
    const f = final.get(e.path)
    if (!f || f.type !== e.type || f.mode !== e.mode || f.size !== e.size || f.target !== e.target) throw new Error(`${e.path} came out wrong`)
  }
  if (final.size !== want.size) throw new Error('the patched app has files the release does not')
}

module.exports = { FORMAT, makeDelta, parseList, applyDelta, planRanges, eachChunk, hashFile, pooled }
