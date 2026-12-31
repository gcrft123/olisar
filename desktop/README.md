# Olisar desktop app (Electron shell)

This directory holds the Electron wrapper that turns Olisar into a self-hosted
desktop application (macOS + Windows). It spawns the PyInstaller-packaged Python
backend (`python -m olisar.runtime`) as a sidecar, opens the dashboard in an
embedded window, and provides a system-tray menu (open dashboard, bot status,
toggle Tailscale Funnel remote access, check for updates, quit).

Contents:

- `main.js` / `preload.js` — Electron main process: backend lifecycle, tray, window.
- `updater.js` — in-app updater (checks GitHub Releases; self-installs).
- `delta.js` — builds the new macOS app from the installed one plus the parts that changed.
- `backend.spec` — PyInstaller spec for the unified backend, incl. the sqlite-vec binary.
- `package.json` — `electron-builder` config: signed + notarized `.dmg`/`.app` (macOS) +
  unsigned NSIS `.exe` (Windows), the GitHub publish target, and the bundled resources.
- `build/` — macOS code-signing bits: the hardened-runtime `entitlements.mac.plist`, an
  `after-pack.js` hook that strips extended attributes before signing, and
  `notarize-dmg.js`, which notarizes + staples + verifies the finished `.dmg`. Also
  `make-delta.js`, which writes the patch files from it.
- `test/` — tests for the updater and for a launch whose backend doesn't start (`npm test`).
- `funnel-sidecar/` — the Go Tailscale Funnel helper (`tsnet`); built into
  `resources/olisar-funnel[.exe]` — see `resources/README.md`.

Build instructions: [`../DOCUMENTATION.md`](../DOCUMENTATION.md#build--run-from-source) and [`../RELEASING.md`](../RELEASING.md).
