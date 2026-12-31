import { useEffect, useId, useRef, useState } from 'react'
import { api } from './api'
import { Icon } from './icons'
import { Modal, confirmDialog, promptDialog, toast } from './overlays'
import { onEnter, serverAt, ServerAccess, ServerProblem, showArrival, useServerAccess, type Platform, type ServerTarget } from './serveraccess'
import { ScreenCorners } from './settings'
import { Cb } from './setup-parts'
import { Badge, Field, Select, type BadgeGlyph, type BadgeTone } from './ui'

// Every bot on a desktop install runs at once, each in its own process behind the gateway
// (olisar/runtime/gateway.py); the console shows one of them. This module is everything that
// looks across bots: the switcher, Settings ▸ Bots, moving a bot, and lending one bot's server
// to another. A console served by a bot directly (a server, a source run) has no gateway, so
// `/api/bots` isn't there and none of this renders.

export type Bot = {
  id: string
  name: string
  created: boolean
  created_at?: string
  /** The bot's process: starting | ready | restarting | failed | stopped. */
  state: string
  /** Everything below comes from the bot itself, so it's absent until the process is up. */
  configured?: boolean
  hosting_mode?: 'local' | 'server'
  server_host?: string
  server_port?: number
  bot?: { running: boolean; ready: boolean; id: string; name: string; avatar: string; error?: BotError | null }
  remote?: boolean
  /** The last lines a bot that couldn't start printed. */
  log?: string
}

type BotList = { profiles: Bot[]; active_id: string; default_id: string }

// One fetch shared by every consumer on screen (the rail, a pre-auth chip, Settings), so they
// can't disagree about which bot is showing. `null` = not loaded yet; `false` = no gateway.
let store: BotList | null | false = null
let inflight: Promise<void> | null = null
const listeners = new Set<() => void>()

// The desktop window opens as soon as there's a console to show, which is before the bots'
// processes are up. So the list read at page load has them all starting, and it stays
// that way on every screen until something reads it again. While any bot is on its way up,
// the list is read again this often, until each one is up or has failed.
const SETTLE_MS = 2000
let settleTimer: ReturnType<typeof setTimeout> | undefined

function settleSoon() {
  clearTimeout(settleTimer)
  settleTimer = undefined
  if (!store || !listeners.size) return
  if (store.profiles.some((b) => b.state !== 'ready' && b.state !== 'failed')) {
    settleTimer = setTimeout(() => { settleTimer = undefined; void loadBots() }, SETTLE_MS)
  }
}

export function loadBots(): Promise<void> {
  if (inflight) return inflight
  inflight = api.botList()
    .then((d: BotList) => { store = d })
    .catch(() => { if (store === null) store = false })
    .finally(() => { inflight = null; listeners.forEach((l) => l()); settleSoon() })
  return inflight
}

export function useBots(pollMs = 0) {
  const [, bump] = useState(0)
  useEffect(() => {
    const l = () => bump((n) => n + 1)
    listeners.add(l)
    // Something that polls wants the list as it is now, not as the last screen read it.
    if (store === null || pollMs) void loadBots()
    const t = pollMs ? setInterval(() => { void loadBots() }, pollMs) : undefined
    return () => { listeners.delete(l); if (t) clearInterval(t) }
  }, [pollMs])
  const list = store || null
  const current = list?.profiles.find((b) => b.id === list.active_id) ?? null
  return {
    /** False on a console with no gateway (a server, a source run) — hide everything bot-level. */
    available: store !== false && store !== null,
    loading: store === null,
    bots: list?.profiles ?? [],
    current,
    activeId: list?.active_id ?? '',
    defaultId: list?.default_id ?? '',
    reload: loadBots,
  }
}

/** A short, honest line about where a bot stands, for the switcher and the list. */
export function botStatus(b: Bot): BadgeGlyph & { label: string; tone: BadgeTone } {
  if (b.state === 'failed') return { label: 'Couldn’t start', tone: 'danger', icon: 'close-circle' }
  if (b.state !== 'ready') return { label: 'Starting…', tone: 'info', busy: true }
  if (!b.configured) return { label: 'Not set up', tone: 'neutral', icon: 'minus-circle' }
  if (b.hosting_mode === 'server') return { label: 'On a server', tone: 'neutral', icon: 'global' }
  if (b.bot?.ready) return { label: 'Online', tone: 'success', icon: 'check-circle' }
  if (b.bot?.running) return { label: 'Connecting…', tone: 'info', busy: true }
  if (b.bot?.error) return { label: 'Can’t connect', tone: 'danger', icon: 'close-circle' }
  return { label: 'Offline', tone: 'warning', icon: 'stop-circle' }
}

export function BotAvatar({ bot, size = 'sm' }: { bot: Bot; size?: 'sm' | 'md' }) {
  const cls = 'server-icon' + (size === 'sm' ? ' sm' : ' bot-av-md')
  return bot.bot?.avatar
    ? <img className={cls} src={bot.bot.avatar} alt="" />
    : <div className={cls + ' ph'} aria-hidden="true">{(bot.name || '?').slice(0, 1).toUpperCase()}</div>
}

/** Point the console at another bot and reload onto it. Nothing stops — every bot keeps
 *  running; auth, servers and settings on screen all belong to the one being shown. */
export async function openBot(id: string): Promise<void> {
  try {
    await api.switchBot(id)
    window.location.reload()
  } catch (e: any) {
    toast(e?.message || 'Couldn’t switch bots', 'danger')
  }
}

export async function addBot(): Promise<void> {
  const name = await promptDialog({
    title: 'Add a bot',
    message: 'You’ll connect its Discord bot next.',
    confirmLabel: 'Add bot',
    prompt: { placeholder: 'e.g. Support bot' },
  })
  if (name === null) return
  try {
    const p = await api.createBot(name.trim() || 'New bot')
    await openBot(p.id)
  } catch (e: any) {
    toast(e?.message || 'Couldn’t add the bot', 'danger')
  }
}

/** A slug for a bot's Tailscale device name, so two bots' addresses don't collide. */
export function deviceNameFor(name: string): string {
  const slug = (name || '').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 40)
  return slug || 'olisar'
}

// ── The switcher ──────────────────────────────────────────────────────────────
// `rail` takes the brand's place at the top of the console's nav rail; `chip` sits in the
// corner of a pre-auth card (setup, sign-in, the server panel), where a bot you can't sign
// into yet still needs a way back to the others. Only rendered once there are two bots —
// with one, there's nothing to switch to and the rail keeps its brand.
export function BotMenu(
  { variant, guard, onManage }:
  { variant: 'rail' | 'chip'; guard?: () => Promise<boolean>; onManage?: () => void },
) {
  const { available, bots, current } = useBots(variant === 'rail' ? 30000 : 0)
  const [open, setOpen] = useState(false)
  const ref = useRef<HTMLDivElement>(null)
  const itemRefs = useRef<(HTMLButtonElement | null)[]>([])
  const [focusAt, setFocusAt] = useState(0)
  const menuId = useId()

  useEffect(() => {
    if (!open) return
    const onDoc = (e: MouseEvent) => { if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false) }
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') setOpen(false) }
    document.addEventListener('mousedown', onDoc)
    document.addEventListener('keydown', onKey)
    void loadBots()  // statuses move; opening the menu is when they're read
    return () => { document.removeEventListener('mousedown', onDoc); document.removeEventListener('keydown', onKey) }
  }, [open])
  // Focus starts on the bot you're on, so the list opens where you are.
  useEffect(() => {
    if (!open) return
    const i = Math.max(0, bots.findIndex((b) => b.id === current?.id))
    setFocusAt(i)
    const t = setTimeout(() => itemRefs.current[i]?.focus(), 0)
    return () => clearTimeout(t)
  }, [open])  // eslint-disable-line react-hooks/exhaustive-deps

  if (!available || !current || bots.length < 2) return null

  const pick = async (b: Bot) => {
    setOpen(false)
    if (b.id === current.id) return
    if (guard && !(await guard())) return
    await openBot(b.id)
  }
  const actions = [
    { key: 'add', label: 'Add a bot', ic: Icon.add, run: () => { setOpen(false); void addBot() } },
    ...(onManage ? [{ key: 'manage', label: 'Manage bots', ic: Icon.settings, run: () => { setOpen(false); onManage() } }] : []),
  ]
  const count = bots.length + actions.length
  const status = botStatus(current)

  return (
    <div className={(variant === 'rail' ? 'bot-switch' : 'bot-chip') + (open ? ' open' : '')} ref={ref}>
      <button
        className={variant === 'rail' ? 'bot-switch-btn' : 'bot-chip-btn'}
        onClick={() => setOpen((o) => !o)}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={open ? menuId : undefined}
        aria-label={`${current.name}, ${status.label}. Switch bot`}
      >
        <BotAvatar bot={current} size={variant === 'rail' ? 'md' : 'sm'} />
        {variant === 'rail' ? (
          <span className="bot-switch-text">
            <span className="name">{current.name}</span>
            <span className="sub">{status.label}</span>
          </span>
        ) : <span className="bot-chip-name">{current.name}</span>}
        <Icon.chevron size={14} className="server-chev" />
      </button>
      {open && (
        <div
          id={menuId}
          className="server-menu bot-menu"
          role="menu"
          aria-label="Switch bot"
          onKeyDown={(e) => {
            const last = count - 1
            let next = focusAt
            if (e.key === 'ArrowDown') next = focusAt >= last ? 0 : focusAt + 1
            else if (e.key === 'ArrowUp') next = focusAt <= 0 ? last : focusAt - 1
            else if (e.key === 'Home') next = 0
            else if (e.key === 'End') next = last
            else return
            e.preventDefault()
            setFocusAt(next)
            itemRefs.current[next]?.focus()
          }}
        >
          {bots.map((b, i) => {
            const s = botStatus(b)
            const on = b.id === current.id
            return (
              <button
                key={b.id}
                ref={(el) => { itemRefs.current[i] = el }}
                role="menuitemradio"
                aria-checked={on}
                tabIndex={i === focusAt ? 0 : -1}
                className={'server-menu-item bot-menu-item' + (on ? ' on' : '')}
                onFocus={() => setFocusAt(i)}
                onClick={() => { void pick(b) }}
              >
                <BotAvatar bot={b} />
                <span className="bot-menu-text">
                  <span className="server-menu-name">{b.name}</span>
                  <span className={'bot-menu-sub ' + s.tone}>{s.label}</span>
                </span>
                {on && <Icon.check size={14} weight="Bold" className="server-menu-check" />}
              </button>
            )
          })}
          <div className="bot-menu-rule" role="separator" />
          {actions.map((a, j) => {
            const i = bots.length + j
            const Glyph = a.ic
            return (
              <button
                key={a.key}
                ref={(el) => { itemRefs.current[i] = el }}
                role="menuitem"
                tabIndex={i === focusAt ? 0 : -1}
                className="server-menu-item bot-menu-action"
                onFocus={() => setFocusAt(i)}
                onClick={a.run}
              >
                <span className="bot-menu-ic"><Glyph size={15} /></span>
                <span className="server-menu-name">{a.label}</span>
              </button>
            )
          })}
        </div>
      )}
    </div>
  )
}

// ── A bot whose process keeps failing ─────────────────────────────────────────
// ── A bot Discord won't let in ──────────────────────────────────────────────────
// The Developer Portal's own names for the intents, so the operator can find the switch.
export const INTENT_NAMES: Record<string, string> = {
  message_content: 'Message Content Intent',
  members: 'Server Members Intent',
  presences: 'Presence Intent',
}
export const intentList = (names: string[]) => names.map((n) => INTENT_NAMES[n] || n).join(' and ')

/** Why the bot stopped on its own, or with `retrying`, why it isn't in yet (BotSupervisor.error
 *  on the backend). */
export type BotError = { kind: 'intents' | 'token' | 'other'; missing?: string[]; app_id?: string; message?: string; retrying?: boolean }

// Why the bot can't connect, and the way back. A refused connection used to be a log line
// and a bot marked "Offline", the same as one switched off on purpose. Reconnecting turns the
// missing intents on where Discord lets the app do that itself; what's left is a switch in
// the Developer Portal, linked.
export function BotProblem({ error, onReconnected, pending }: {
  error: BotError
  onReconnected: () => void
  /** Reconnected, and the screen is waiting for the bot to come in: keep the button working. */
  pending?: boolean
}) {
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  // Intents Discord wouldn't let the app turn on itself, from the last reconnect.
  const [left, setLeft] = useState<{ missing: string[]; appId: string } | null>(null)
  const missing = left?.missing ?? error.missing ?? []
  const appId = left?.appId || error.app_id || ''
  const botPage = `https://discord.com/developers/applications${appId ? `/${appId}/bot` : ''}`
  async function reconnect() {
    setBusy(true); setErr('')
    try {
      const r = await api.botReconnect()
      if (r?.intents_missing?.length) setLeft({ missing: r.intents_missing, appId: r.app_id || '' })
      else { setLeft(null); onReconnected() }
    } catch (e: any) {
      setErr(e?.message || 'Couldn’t reconnect.')
    } finally {
      setBusy(false)
    }
  }
  const text = error.kind === 'token'
    ? <>Discord rejected the bot token. Reset this bot under Settings → Bots to paste a new one.</>
    : error.kind === 'other'
      ? error.retrying
        ? <>The bot is still trying. The last attempt failed: {error.message}</>
        : <>The bot stopped: {error.message}</>
      : left
        ? <>Turn on <b>{intentList(missing)}</b> on <a href={botPage} target="_blank" rel="noreferrer">the Bot page</a>, under Privileged Gateway Intents, then try again.</>
        : missing.length
          ? <>Discord refused it because <b>{intentList(missing)}</b> {missing.length > 1 ? 'are' : 'is'} off.</>
          : <>Discord refused it over its intents, which are on now.</>
  const action = error.kind === 'intents' && missing.length && !left ? 'Turn on and reconnect' : 'Try again'
  return (
    <>
      <p>{text}</p>
      {err && <p className="err">{err}</p>}
      <div className="login-actions">
        <button className="primary" disabled={busy || pending} onClick={reconnect}>{busy || pending ? <><span className="spinner" /> Reconnecting…</> : action}</button>
      </div>
    </>
  )
}

// Shown instead of the console when the bot on screen couldn't start. Without it the console
// would sit on "couldn't reach the backend" with no way to the bots that are fine.
export function BotFailed({ bot }: { bot: Bot }) {
  const [busy, setBusy] = useState(false)
  // The error is the last line a crash prints, so open the log at its end.
  const logRef = useRef<HTMLPreElement>(null)
  useEffect(() => { if (logRef.current) logRef.current.scrollTop = logRef.current.scrollHeight }, [bot.log])
  const retry = async () => {
    setBusy(true)
    try { await api.restartBot(bot.id) } catch { /* the reload shows where it stands */ }
    setTimeout(() => window.location.reload(), 4000)
  }
  return (
    <div className="login">
      <div className="box wide">
        <ScreenCorners />
        <div className="mark warn"><Icon.warn size={26} weight="Bold" /></div>
        <h1>{bot.name} couldn’t start</h1>
        <p>Your other bots aren’t affected. The end of its output:</p>
        <pre ref={logRef} className="srv-logs bot-failed-log">{(bot.log || '').trim() || '(no output)'}</pre>
        <div className="login-actions">
          <button className="primary" disabled={busy} onClick={retry}>{busy ? 'Restarting…' : 'Try again'}</button>
        </div>
      </div>
    </div>
  )
}

// ── Settings ▸ Bots ───────────────────────────────────────────────────────────

export function BotsPane({ Head }: { Head: (p: { title: string; sub?: string }) => JSX.Element }) {
  const { bots, activeId, defaultId, loading, reload } = useBots(8000)
  const [busy, setBusy] = useState(false)
  const [moving, setMoving] = useState<Bot | null>(null)

  const rename = async (b: Bot) => {
    const name = await promptDialog({
      title: 'Rename bot',
      confirmLabel: 'Rename',
      prompt: { placeholder: 'Bot name', defaultValue: b.name },
    })
    if (name === null || !name.trim() || name.trim() === b.name) return
    try { await api.renameBot(b.id, name.trim()); void reload() }
    catch (e: any) { toast(e?.message || 'Couldn’t rename the bot', 'danger') }
  }

  const makeDefault = async (b: Bot) => {
    if (b.id === defaultId || busy) return
    try { await api.setDefaultBot(b.id); toast(`The console opens on ${b.name}`, 'success'); void reload() }
    catch (e: any) { toast(e?.message || 'Couldn’t set the default', 'danger') }
  }

  const restart = async (b: Bot) => {
    try { await api.restartBot(b.id); toast(`Restarting ${b.name}`, 'neutral'); void reload() }
    catch (e: any) { toast(e?.message || 'Couldn’t restart the bot', 'danger') }
  }

  const del = async (b: Bot) => {
    const ok = await confirmDialog({
      tone: 'danger',
      title: `Delete ${b.name}?`,
      message: (
        <>
          This stops <b>{b.name}</b> and permanently deletes everything this app stores for it:
          its token, settings, and memory.
          {b.hosting_mode === 'server' && <> Its server keeps running until you stop it there.</>}{' '}
          <strong style={{ color: 'var(--danger)' }}>This can’t be undone.</strong>
        </>
      ),
      requirePhrase: { phrase: b.name },
      confirmLabel: 'Delete bot',
    })
    if (!ok) return
    setBusy(true)
    try { await api.deleteBot(b.id); toast(`Deleted ${b.name}`, 'neutral') }
    catch (e: any) { toast(e?.message || 'Couldn’t delete the bot', 'danger') }
    finally { setBusy(false); void reload() }
  }

  const reset = async (b: Bot) => {
    const ok = await confirmDialog({
      tone: 'danger',
      title: `Reset ${b.name}'s configuration?`,
      message: (
        <>
          Clears <b>{b.name}</b>’s Discord credentials, API keys, and hosting setup
          {b.hosting_mode === 'server' ? '' : ', and takes it offline'}. It <b>keeps</b> its
          persona, memory, knowledge, and settings, and you’ll set it up again.
          {b.hosting_mode === 'server' && <> Its server keeps running until you stop it there.</>}{' '}
          <strong style={{ color: 'var(--danger)' }}>This can’t be undone.</strong>
        </>
      ),
      requirePhrase: { phrase: b.name },
      confirmLabel: 'Reset configuration',
    })
    if (!ok) return
    try {
      const r = await api.resetBot(b.id)
      if (r?.active) window.location.reload()  // App re-routes to setup
      else { toast(`Reset ${b.name}`, 'neutral'); void reload() }
    } catch (e: any) { toast(e?.message || 'Couldn’t reset the bot', 'danger') }
  }

  return (
    <>
      <Head title="Bots" sub="They all run at once. Switching changes which one this console shows." />
      {loading ? null : (
        <div className="bot-list">
          {bots.map((b) => {
            const isCurrent = b.id === activeId
            const isDefault = b.id === defaultId
            const { label, ...chip } = botStatus(b)
            const up = b.state === 'ready'
            // Healthy is the default and says nothing, so only a bot that isn't up gets a chip.
            // A server-hosted bot's line is where it runs, not whether it's down, so it stays text.
            const healthy = up && !!b.configured && (b.hosting_mode === 'server' || !!b.bot?.ready)
            const hostedAt = healthy && b.hosting_mode === 'server'
              ? 'On a server' + (b.server_host ? ` · ${serverAt(b.server_host, b.server_port)}` : '') : ''
            return (
              <div key={b.id} className={'bot-row' + (isCurrent ? ' on' : '')}>
                <span className="bot-ic"><BotAvatar bot={b} /></span>
                {/* Where a healthy server bot runs is a hover detail, not a second line of text
                    competing with its name for the row's ~120px. The visually hidden copy is
                    what a screen reader gets, since the tooltip is drawn for the pointer. */}
                <div className="bot-name">
                  <span className="bot-title" data-tip={hostedAt || undefined}>{b.name}</span>
                  {hostedAt && <span className="visually-hidden">, {hostedAt}</span>}
                </div>
                {/* No Default chip: the filled star beside Open already says this bot opens on
                    launch, and the chip was the same fact twice in one row. */}
                <div className="bot-badges">
                  {!healthy && <Badge {...chip}>{label}</Badge>}
                  {isCurrent && <Badge icon="record-audio-circle">Current</Badge>}
                </div>
                <div className="bot-actions">
                  {/* Disabled, not hidden: every row shows the same controls in the same
                      order, so a position always means the same action and the row never
                      reflows as state changes. The Current chip and the filled star already
                      say why a control is off, on screen. */}
                  {b.state === 'failed'
                    ? <button disabled={busy} onClick={() => restart(b)} aria-label={`Try starting ${b.name} again`}>Retry</button>
                    : <button disabled={busy || isCurrent} onClick={() => openBot(b.id)} aria-label={`Open ${b.name}`}>Open</button>}
                  <button className="ghost icon-btn sm" data-tip="Open on launch"
                    aria-label={isDefault ? `${b.name} already opens on launch` : `Open ${b.name} when the app starts`}
                    disabled={busy || isDefault} onClick={() => makeDefault(b)}>
                    <Icon.star size={14} weight={isDefault ? 'Bold' : 'Linear'} />
                  </button>
                  <button className="ghost icon-btn sm" data-tip="Rename" aria-label={`Rename ${b.name}`} disabled={busy} onClick={() => rename(b)}>
                    <Icon.edit size={14} />
                  </button>
                  <button className="ghost icon-btn sm" data-tip="Move / change hosting"
                    aria-label={`Move ${b.name} or change its hosting`}
                    disabled={busy || !up || !b.configured} onClick={() => setMoving(b)}>
                    <Icon.remote size={14} />
                  </button>
                  <span className="row-divider" aria-hidden="true" />
                  <button className="danger icon-btn sm" data-tip="Reset configuration" aria-label={`Reset ${b.name}'s configuration`}
                    disabled={busy || !up} onClick={() => reset(b)}>
                    <Icon.eraser size={14} />
                  </button>
                  <button className="danger" aria-label={`Delete ${b.name}`}
                    disabled={busy || isCurrent || bots.length < 2} onClick={() => del(b)}>
                    <Icon.trash size={14} /> Delete
                  </button>
                </div>
              </div>
            )
          })}
        </div>
      )}
      <div className="settings-row">
        <button disabled={busy} onClick={addBot}><Icon.add size={14} /> Add a bot</button>
      </div>
      {moving && (
        <MoveBotModal
          bot={moving}
          others={bots.filter((o) => o.id !== moving.id)}
          onClose={() => setMoving(null)}
          onMoved={() => { if (moving.id === activeId) window.location.reload(); else { setMoving(null); void reload() } }}
        />
      )}
    </>
  )
}

export type SharedServer = { from: Bot; host: string; port: number; names: string[] }

/** Servers other bots already run on, what a bot can be put next to. One entry per host and
 *  port: two machines behind one address are told apart by the port. */
export function sharedServers(bots: Bot[], exceptId: string): SharedServer[] {
  const byServer = new Map<string, SharedServer>()
  for (const b of bots) {
    if (b.id === exceptId || b.state !== 'ready' || b.hosting_mode !== 'server' || !b.server_host) continue
    const port = b.server_port || 22
    const key = serverAt(b.server_host, port)
    const seen = byServer.get(key)
    if (seen) seen.names.push(b.name)
    else byServer.set(key, { from: b, host: b.server_host, port, names: [b.name] })
  }
  return [...byServer.values()]
}

export function serverLabel(s: SharedServer): string {
  const who = s.names.length === 1 ? `${s.names[0]}’s server` : `${s.names.slice(0, -1).join(', ')} and ${s.names[s.names.length - 1]}’s server`
  return `${who} (${serverAt(s.host, s.port)})`
}

// ── Moving a bot ──────────────────────────────────────────────────────────────
// Change where a bot runs (this computer ↔ a server), carrying its data across and keeping
// the old copy as a backup. Any bot can move — it happens inside that bot's own process — and
// "a server" can be one another bot already runs on, which needs nothing new from the operator.
function MoveBotModal(
  { bot, others, onClose, onMoved }:
  { bot: Bot; others: Bot[]; onClose: () => void; onMoved: () => void },
) {
  const curMode = bot.hosting_mode === 'server' ? 'server' : 'local'
  const curHost = bot.server_host || ''
  const curPort = bot.server_port || 22
  const shared = sharedServers(others, bot.id).filter((s) => s.host !== curHost || s.port !== curPort)
  // 'local' | 'cloud' | 'own' (a server the operator names) | 'share:<bot id>'
  const [target, setTarget] = useState<string>(curMode === 'local' ? (shared.length ? 'share:' + shared[0].from.id : 'cloud') : 'local')
  const cloud = useServerAccess({ user: 'ubuntu', botId: bot.id })
  const own = useServerAccess({ botId: bot.id })
  const access = target === 'cloud' ? cloud : target === 'own' ? own : null
  const [moving, setMoving] = useState(false)
  // A move that names no server here (back to this computer, or next to another bot) fails
  // with nothing to correct, so it says why in the same place the fields would.
  const [problem, setProblem] = useState<{ error: string; fix?: string; platform?: Platform } | null>(null)
  const [log, setLog] = useState('')
  const problemRef = useRef<HTMLDivElement>(null)
  const movingRef = useRef<HTMLDivElement>(null)
  useEffect(() => { if (problem) showArrival(problemRef.current) }, [problem])
  useEffect(() => { if (moving) showArrival(movingRef.current) }, [moving])
  const titleId = useId()

  const options = [
    ...(curMode === 'server' ? [{ value: 'local', label: 'This computer' }] : []),
    ...shared.map((s) => ({ value: 'share:' + s.from.id, label: serverLabel(s) })),
    { value: 'cloud', label: 'A cloud server' },
    { value: 'own', label: 'Your own server' },
  ]

  const doMove = async () => {
    if (moving || access?.checking) return
    setProblem(null); setLog('')
    let to: ServerTarget | null = null
    if (access) {
      to = access.target()
      if (!to) return
      if (curMode === 'server' && to.host === curHost && to.port === curPort) return access.fail({ error: `${bot.name} already runs on that server.` })
    }
    setMoving(true)
    try {
      if (target.startsWith('share:')) {
        const s = await api.shareServer(target.slice(6), bot.id)
        if (!s?.ok) { setProblem({ error: s?.error || 'Couldn’t use that server.', fix: s?.fix, platform: s?.platform }); setMoving(false); return }
        to = { host: s.host, user: s.user || 'ubuntu', port: s.port || 22, password: '' }
      }
      const r = await api.moveBot(bot.id, to ? { target: 'server', ...to } : { target: 'local' })
      if (!r?.ok) {
        setMoving(false)
        setLog(r?.log || '')
        if (access) return access.fail({ ...r, error: r?.error || 'Move failed.' })
        if (!to || !r?.needs_password) return setProblem({ error: r?.error || 'Move failed.', fix: r?.fix, platform: r?.platform })
        // The other bot's server wants a password, which only the fields ask for.
        own.load(to)
        setTarget('own')
        return own.fail(r)
      }
      access?.done()
      toast(r.note || `Moved ${bot.name}`, 'success')
      onMoved()
    } catch (e: any) {
      setMoving(false)
      if (access) access.fail({ error: e?.message || 'Move failed.' })
      else setProblem({ error: e?.message || 'Move failed.' })
    }
  }

  const curLabel = curMode === 'server' ? `a server${curHost ? ` (${serverAt(curHost, curPort)})` : ''}` : 'this computer'

  return (
    <Modal className="confirm-dialog move-dialog" labelledBy={titleId} onClose={onClose} dismissable={!moving}>
        <div className="confirm-head">
          <div className="confirm-icon"><Icon.remote size={22} weight="Bold" aria-hidden /></div>
          <div className="confirm-text">
            <div className="confirm-title" id={titleId}>Move {bot.name}</div>
            <div className="confirm-msg">Currently runs on <b>{curLabel}</b>.</div>
          </div>
        </div>

        <div className="move-body" onKeyDown={onEnter(() => { void doMove() })}>
          <div className="callout tip">
            <span className="ic"><Icon.check size={17} weight="Bold" /></span>
            <div className="callout-body">Its persona, memory, knowledge, and uploaded docs move with it. The old copy is kept as a backup.</div>
          </div>

          <Field label="Move to">
            <Select value={target} onChange={(t) => { setTarget(t); setProblem(null); setLog('') }} options={options} />
          </Field>

          {access && <ServerAccess key={target} s={access} kind={target === 'cloud' ? 'cloud' : 'own'} sshHelp verb="Moving the bot" busy={moving} />}

          {moving && (
            <div className="callout note" ref={movingRef}>
              <span className="ic"><span className="spinner" /></span>
              <div className="callout-body">Moving {bot.name}. This can take a few minutes. Keep this window open.</div>
            </div>
          )}
          {problem && <div ref={problemRef}><ServerProblem {...problem} /></div>}
          {log && <Cb file="move log" code={log} />}
        </div>

        <div className="confirm-foot">
          <button className="ghost" disabled={moving} onClick={onClose}>Cancel</button>
          <button className="primary" disabled={moving || !!access?.checking} onClick={doMove}>{moving ? 'Moving…' : 'Move bot'}</button>
        </div>
    </Modal>
  )
}
