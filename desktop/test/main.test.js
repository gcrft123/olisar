// The desktop shell: what a launch does when the backend doesn't start.
//
// Run:  cd desktop && npm test
//
// Electron is stubbed, and the backend is a short shell script.

const test = require('node:test')
const assert = require('node:assert')
const fs = require('fs')
const os = require('os')
const path = require('path')
const Module = require('module')
const { EventEmitter } = require('events')

let electron = null
const load = Module._load
Module._load = (name, ...rest) => (name === 'electron' ? electron : load(name, ...rest))

const unix = { skip: process.platform === 'win32' && 'needs a shell script for a backend', timeout: 20000 }

// Launches the app with `script` as its backend, or with none, and settles once it has shown an
// error and had the chance to act on it. `exited` settles if the app then quits.
async function launch(t, script) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'olisar-test-'))
  const run = { dir, errors: [], quits: 0, windows: [] }
  const tmpdir = process.env.TMPDIR
  process.env.TMPDIR = dir  // a launch clears old update files out of the temp folder
  t.after(async () => {
    electron.app.quit()  // a failed test can leave the backend running
    await run.exited
    if (tmpdir === undefined) delete process.env.TMPDIR
    else process.env.TMPDIR = tmpdir
    fs.rmSync(dir, { recursive: true, force: true })
  })
  fs.mkdirSync(path.join(dir, 'backend'))
  if (script) fs.writeFileSync(path.join(dir, 'backend', 'olisar-backend'), `#!/bin/sh\n${script}\n`, { mode: 0o755 })
  process.resourcesPath = dir

  const app = new EventEmitter()
  run.exited = new Promise((resolve) => {
    Object.assign(app, {
      isPackaged: true, setName() {}, getVersion: () => '2.2.0', getPath: () => dir,
      requestSingleInstanceLock: () => true, whenReady: () => Promise.resolve(),
      quit() {
        run.quits++
        let held = false
        app.emit('before-quit', { preventDefault() { held = true } })
        if (!held) resolve()
      },
    })
  })
  class BrowserWindow extends EventEmitter {
    static getAllWindows() { return run.windows }
    constructor() {
      super()
      this.webContents = Object.assign(new EventEmitter(), { setWindowOpenHandler() {} })
      run.windows.push(this)
    }
    loadURL() {}
    hide() {}
    destroy() { run.windows = run.windows.filter((w) => w !== this); this.emit('closed') }
  }
  class Tray extends EventEmitter { setToolTip() {} setContextMenu() {} destroy() {} }
  const shown = new Promise((resolve) => {
    electron = {
      app, BrowserWindow, Tray, shell: {}, Notification: {},
      Menu: { buildFromTemplate: (items) => items },
      nativeImage: { createFromPath() {} },
      ipcMain: { handle() {} },
      screen: { getPrimaryDisplay: () => ({ workAreaSize: { width: 1440, height: 900 } }) },
      session: { defaultSession: { clearCache: async () => {}, webRequest: { onBeforeSendHeaders() {} } } },
      dialog: { showErrorBox(title, text) { run.errors.push(text); resolve() } },
    }
  })
  for (const file of ['../main', '../updater']) delete require.cache[require.resolve(file)]
  require('../main')
  await shown
  await new Promise(setImmediate)
  return run
}

test('a backend that stops while starting closes the app after one error', unix, async (t) => {
  const run = await launch(t, 'exit 3')
  assert.deepStrictEqual(run.errors, ["The backend didn't start.\n\nIt stopped while it was starting."])
  assert.deepStrictEqual(run.windows, [])
  assert.strictEqual(run.quits, 1)
  await run.exited
})

test("a backend that can't be run closes the app after one error", unix, async (t) => {
  const run = await launch(t)
  assert.strictEqual(run.errors.length, 1)
  assert.match(run.errors[0], /ENOENT[^]*Expected at: /)
  assert.strictEqual(run.quits, 1)
  await run.exited
})

test('a backend that never answers is stopped before the app closes', unix, async (t) => {
  t.mock.timers.enable({ apis: ['Date'], now: Date.now() })
  const clock = setInterval(() => t.mock.timers.tick(61000), 50)
  t.after(() => clearInterval(clock))
  // It runs until its stdin closes, which is how the app asks it to stop.
  const run = await launch(t, 'cat\ntouch "$OLISAR_DATA_DIR/stopped"')
  assert.deepStrictEqual(run.errors, ["The backend didn't start.\n\nIt did not answer in time."])
  assert.strictEqual(run.quits, 1)
  await run.exited
  assert.ok(fs.existsSync(path.join(run.dir, 'stopped')), 'the backend was cut off')
})
