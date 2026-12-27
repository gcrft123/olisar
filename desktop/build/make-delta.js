#!/usr/bin/env node
// Makes the two files a macOS install patches itself with (see ../delta.js), from the finished
// .dmg. Run after `npm run release:mac`: the app has to be the notarized, stapled one people
// get, or a patched install wouldn't match it.
//
//   node build/make-delta.js [path/to/Olisar.dmg]     default: every .dmg in out/
//
// Writes <name>.delta.json.gz and <name>.delta.pack beside the .dmg. A release without them
// still updates; it's downloaded whole.

const fs = require('fs')
const os = require('os')
const path = require('path')
const zlib = require('zlib')
const { execFileSync } = require('child_process')
const { makeDelta } = require('../delta')

async function build(dmg) {
  const base = dmg.replace(/\.dmg$/i, '')
  const { version } = require('../package.json')
  const mount = fs.mkdtempSync(path.join(os.tmpdir(), 'olisar-delta-'))
  execFileSync('hdiutil', ['attach', dmg, '-readonly', '-nobrowse', '-mountpoint', mount], { stdio: 'ignore' })
  try {
    const list = await makeDelta(path.join(mount, 'Olisar.app'), version, `${base}.delta.pack`)
    fs.writeFileSync(`${base}.delta.json.gz`, zlib.gzipSync(JSON.stringify(list), { level: 9 }))
    const mb = (f) => `${(fs.statSync(f).size / 1e6).toFixed(1)} MB`
    console.log(`  • ${path.basename(base)}: ${list.entries.length} entries, ${list.chunks.length} chunks, ` +
      `list ${mb(`${base}.delta.json.gz`)}, pack ${mb(`${base}.delta.pack`)}`)
  } finally {
    execFileSync('hdiutil', ['detach', mount, '-force'], { stdio: 'ignore' })
    fs.rmdirSync(mount)
  }
}

async function main() {
  const out = path.join(__dirname, '..', 'out')
  const dmgs = process.argv[2]
    ? [path.resolve(process.argv[2])]
    : fs.readdirSync(out).filter((n) => n.endsWith('.dmg')).map((n) => path.join(out, n))
  if (!dmgs.length) throw new Error(`no .dmg in ${out}`)
  for (const dmg of dmgs) await build(dmg)
}

main().catch((err) => { console.error(err); process.exit(1) })
