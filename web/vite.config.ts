import { defineConfig, type Plugin } from 'vite'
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

// Every Solar icon carries its drawing in six weights, and the console uses two of them (the
// "Two weights by state" rule in DESIGN.md, which design-lint holds it to). The other four
// were a third of the entry file. Only builds go through this; `vite` serves all six.
function iconWeights(): Plugin {
  return {
    name: 'olisar-icon-weights',
    apply: 'build',
    transform(code, id) {
      if (!/@solar-icons\/react\/dist\/esm\/defs\//.test(id)) return
      const kept = code.replace(/\n\t\["(?!Bold"|Linear")\w+"[\s\S]*?(?=\n\t\["|\n\]\))/g, '')
      if (!kept.includes('["Bold"') || !kept.includes('["Linear"') || kept.length === code.length) {
        this.error(`${id} isn't laid out the way iconWeights expects, so check it against the installed @solar-icons/react`)
      }
      return { code: kept, map: null }
    },
  }
}

export default defineConfig({
  plugins: [react(), iconWeights(), ...(MOCK ? [mockPlugin()] : [])],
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
