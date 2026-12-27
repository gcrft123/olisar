// Starts the console's first API reads while its script is still downloading.
//
// The console asks who's signed in, then which servers they have, then for the page itself,
// each waiting on the last. Over remote access every one of those is a round trip through
// Tailscale's relay, after the script's own. None of them needs the script, so they go out with
// it, and req() in api.ts picks up the answers.
//
// vite.config.ts compiles this file and puts it inline at the top of index.html, ahead of the
// stylesheets, which would hold it up. So it can't import anything, and has to stay small.

void (() => {
  type Early = NonNullable<Window['__olisarEarly']>
  const early: Early = new Map()
  window.__olisarEarly = early

  const get = (path: string, guild = ''): Promise<Response> => {
    const res = fetch(path, { credentials: 'include', headers: guild ? { 'X-Guild-Id': guild } : {} })
    res.catch(() => {})  // req() asks again
    early.set(path, { guild, res })
    return res
  }

  // What's on screen first on each page. A page that isn't listed asks for itself.
  const pages: Record<string, string[]> = {
    persona: ['persona'],
    behavior: ['config', 'models', 'proactivity'],
    messages: ['messages', 'persona'],
    channels: ['proactivity'],
    access: ['config', 'roles'],
    members: ['profiles', 'roles'],
    extensions: ['extensions'],
  }
  let started = false
  const page = (guild: string) => {
    if (started) return
    started = true
    const tab = location.hash.replace(/^#\/?/, '').split(/[/?]/)[0]
    // The sidebar's own reads, then the page's.
    for (const p of ['channels', 'keys', 'billing', 'usage/live', 'bot/status', 'guilds/pending', ...(pages[tab || 'persona'] ?? [])]) {
      get('/api/' + p, guild)
    }
  }

  get('/api/bots')
  get('/api/setup/status')
  // Signed out of the console, the app asks for a member's session next.
  get('/api/me').then((r) => { if (r.status === 401) get('/api/member/session') }, () => {})

  // The server the console showed last time, or on a first visit the one it will pick.
  let last: string | null = null
  try { last = localStorage.getItem('olisar.guild.last') } catch { /* storage is off */ }
  if (last) page(last)
  get('/api/guilds')
    .then((r) => (r.ok ? r.clone().json() : []))
    .then((gs: { id: string }[]) => { if (gs.length) page(gs[0].id) })
    .catch(() => {})
})()
