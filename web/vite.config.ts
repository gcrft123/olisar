import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { defineConfig, transformWithEsbuild, type Plugin } from 'vite'
import react from '@vitejs/plugin-react'
import { configureMock, handle } from './mock/fixture'

// ── Dev-only fixture ─────────────────────────────────────────────────────────
// `USAGE_MOCK=1 npm run dev` serves canned API responses for the whole console from
// mock/fixture.ts. Off by default (normal dev proxies to :8000, prod is unaffected).
// SETUP_MOCK, FRESH_MOCK, MOCK_ROLE, BOT_MOCK, USAGE_STATE, TIER_MOCK and REPLAY_MOCK pick which state it
// starts in (see MockEnv).
const MOCK = !!process.env.USAGE_MOCK

function mockPlugin(): Plugin {
  configureMock({
    setup: process.env.SETUP_MOCK, fresh: process.env.FRESH_MOCK, role: process.env.MOCK_ROLE,
    bot: process.env.BOT_MOCK, usage: process.env.USAGE_STATE, tier: process.env.TIER_MOCK,
    replay: process.env.REPLAY_MOCK,
  })
  return {
    name: 'olisar-usage-mock',
    configureServer(server) {
      server.middlewares.use((req, res, next) => {
        handle(req, req.url || '', (obj, status = 200) => {
          res.statusCode = status
          res.setHeader('Content-Type', 'application/json')
          res.end(JSON.stringify(obj))
        }, next)
      })
    },
  }
}

// Puts src/early.ts inline at the top of index.html (see that file). Left out of a demo build,
// where the script answers the API and nothing else can.
function earlyPlugin(): Plugin {
  const file = fileURLToPath(new URL('./src/early.ts', import.meta.url))
  return {
    name: 'olisar-early',
    async transformIndexHtml(html) {
      if (process.env.VITE_DEMO) return html
      const { code } = await transformWithEsbuild(readFileSync(file, 'utf8'), file, { minify: true, sourcemap: false })
      // After the charset, which a browser only looks for in the first 1024 bytes.
      const charset = '<meta charset="UTF-8" />'
      if (!html.includes(charset)) throw new Error(`index.html has no ${charset} to put early.ts after`)
      return html.replace(charset, () => `${charset}\n    <script>${code.trim()}</script>`)
    },
  }
}

// Solar draws every icon in six weights and ships them together. The console uses two
// (DESIGN.md, Iconography), and the other four were 30% of its script. This drops them from
// the build; design-lint fails on a weight that isn't here, since `vite dev` still shows it.
const ICON_WEIGHTS = new Set(['Linear', 'Bold'])

function iconWeightsPlugin(): Plugin {
  return {
    name: 'olisar-icon-weights',
    apply: 'build',
    transform(code, id) {
      if (!/@solar-icons\/react\/dist\/esm\/defs\//.test(id)) return null
      // Each file is one `new Map([[weight, drawing], …])`.
      const body = (this.parse(code) as any).body
      const map = body.flatMap((n: any) => n.declarations ?? []).find((d: any) => d.init?.callee?.name === 'Map')
      const entries: any[] = map?.init.arguments[0]?.elements ?? []
      const kept = entries.filter((e) => ICON_WEIGHTS.has(e.elements[0].value))
      if (kept.length !== ICON_WEIGHTS.size) this.error(`${id} isn't laid out the way iconWeightsPlugin expects`)
      const list = map.init.arguments[0]
      return {
        code: code.slice(0, list.start) + '[' + kept.map((e) => code.slice(e.start, e.end)).join(',') + ']' + code.slice(list.end),
        map: null,
      }
    },
  }
}

export default defineConfig({
  plugins: [react(), earlyPlugin(), iconWeightsPlugin(), ...(MOCK ? [mockPlugin()] : [])],
  server: {
    port: process.env.PORT ? Number(process.env.PORT) : 5173,
    // In dev, proxy API + auth to the FastAPI server so the browser sees a
    // single origin (:5173). This keeps the OAuth cookie/redirect flow simple —
    // leave VITE_API_BASE empty so the app calls same-origin /api and /auth.
    // With USAGE_MOCK the mock plugin answers /api itself, so skip the proxy.
    proxy: MOCK ? undefined : {
      '/api': 'http://localhost:8000',
      '/auth': 'http://localhost:8000',
    },
  },
})
