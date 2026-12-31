import React, { Suspense, useEffect, useId, useLayoutEffect, useRef, useState } from 'react'
import { api, setGuild as apiSetGuild, setOnUnauthorized, Unauthorized } from './api'
import { botName, setBotName } from './botname'
import { Modal, confirmDialog, fromToasts, restoreFocus, toast } from './overlays'
import { Icon, CheckMark, CloseX, CopyGlyph, DiscordLogo, type IconName } from './icons'
import { Persona } from './pages/persona'
import { Behavior } from './pages/behavior'
import { Messages } from './pages/messages'
import { Channels } from './pages/channels'
import { Access } from './pages/access'
import { Knowledge } from './pages/knowledge'
import { Members } from './pages/members'
import { Extensions } from './pages/extensions'
import { ApiKeys } from './pages/keys'
import { AI_STUDIO_KEYS, usd, type Billing } from './billing'
import type { SetupStatus } from './setup'
import { lazyPage, preloadPages } from './lazypage'
import { Onboarding, Pane, useArrived, useForm, useInert, useShell } from './onboarding'
import { SHAPE } from './form'
import { BotFailed, BotMenu, BotProblem, intentList, useBots, type BotError } from './bots'
import { SECTIONS as SETTINGS_SECTIONS, FeedbackButton, FeedbackHost, ScreenCorners, SettingsModal, clearPendingReport, pendingReport, type SectionId } from './settings'
import type { FeedbackPrefill } from './feedback'
import { Badge, PageBoundary, Spinner, copyText, currentPageActions, hasDraft, hasUnsavedChanges, usePoll, type BadgeGlyph, type BadgeTone } from './ui'
import { CommandPalette, usePaletteHotkey, type Command } from './palette'
import { uiScale } from './theme'

const Usage = lazyPage(() => import('./usage').then((m) => ({ default: m.Usage })))
const Docs = lazyPage(() => import('./docspage'))
const Developer = lazyPage(() => import('./developer').then((m) => ({ default: m.Developer })))
const loadMember = () => import('./member')
const MemberPortal = lazyPage(() => loadMember().then((m) => ({ default: m.MemberPortal })))
const SetupWizard = lazyPage(() => import('./setup').then((m) => ({ default: m.SetupWizard })))
const ServerControlPanel = lazyPage(() => import('./server').then((m) => ({ default: m.ServerControlPanel })))

// Settings as the first-run frame offers it: setup and sign-in, then the server panel, which
// also reads the VM's logs.
const FIRST_RUN_SECTIONS: SectionId[] = ['general', 'bots', 'updates', 'desktop', 'feedback']
const SERVER_SECTIONS: SectionId[] = ['general', 'bots', 'logs', 'server-remote', 'updates', 'desktop', 'feedback']

const NAV: { id: string; label: string; ic: IconName }[] = [
  { id: 'persona', label: 'Persona', ic: 'persona' },
  { id: 'behavior', label: 'Behavior', ic: 'behavior' },
  { id: 'messages', label: 'Command replies', ic: 'messages' },
  { id: 'channels', label: 'Channels', ic: 'channels' },
  { id: 'access', label: 'Access', ic: 'access' },
  { id: 'knowledge', label: 'Knowledge', ic: 'knowledge' },
  { id: 'members', label: 'Members', ic: 'members' },
  { id: 'extensions', label: 'Extensions', ic: 'extensions' },
  { id: 'keys', label: 'API keys', ic: 'keys' },
  { id: 'usage', label: 'Usage', ic: 'usage' },
]

// Every id the router may resolve. Developer is included even when the tab is hidden:
// a non-developer landing on #/developer should be redirected, not shown a blank page.
// Ids the router will resolve. `developer` is deliberately absent: it isn't a tab for most
// operators, so a typed `#/developer` falls back to the current page and rewrites the URL
// rather than rendering operator tooling to someone the rail hides it from.
const TAB_IDS = new Set([...NAV.map((n) => n.id), 'docs'])

// The settings each page owns, so "quiet hours" or "context window" reaches Behavior
// rather than whichever documentation paragraph happens to mention it.
const PAGE_KEYWORDS: Record<string, string> = {
  persona: 'name system prompt style notes about me bio character tone test chat',
  behavior: 'triggers dms mentions ping everyone here model web search context window summary threshold glossary mine persona rebuild proactivity eagerness confidence cooldown quiet hours reactions presence voice',
  messages: 'command replies ping watch unwatch status learn url site doc forget me dm indexing proactive privacy rate limited blank access denied tool pin placeholders',
  channels: 'mode memory respond both resource feed off indexing search index category forum',
  access: 'roles allowed blocked open restrict lock out permissions pin self edit own settings',
  knowledge: 'knowledge base sources crawl glossary facts mine search index reindex clear memory danger zone activity',
  members: 'profiles impressions remembered facts roles avatars',
  extensions: 'marketplace import olx publish permissions welcome star citizen dice calculator uex token',
  keys: 'gemini cloudflare workers ai images api key token secret credentials account id',
  usage: 'quota rate limits requests tokens rpm tpm by model by process free tier',
  docs: 'documentation help guide reference',
}

type Guild = { id: string; name: string; icon: string }
// From /api/invite. `available` is false when the bot is private and this isn't its operator.
type Invite = { url: string; available: boolean }
type TunnelInfo = { available: boolean; running: boolean; helper: boolean; hostname: string; public_url: string }
const GUILD_KEY = 'olisar_guild'
// The server on screen last, whichever bot's it was: early.ts reads it before the script loads.
const LAST_GUILD_KEY = 'olisar.guild.last'
// Every bot's console is the same origin, so each remembers its server under its own key
// (the original bot keeps the old one, and with it the selection it already had).
const guildKey = (botId: string) => (botId && botId !== 'default' ? `${GUILD_KEY}:${botId}` : GUILD_KEY)

// The console lives at one URL, so Back left the app entirely, a refresh always landed on
// Persona, and no view could be linked to or bookmarked. The tab is in the hash: cheap
// (no server routing needed for a file-served SPA), survives a reload, and gives the
// browser's own Back/Forward something real to move through.
function useTabRouting(
  tab: string,
  setTab: (id: string) => void,
  guard: (what: string) => Promise<boolean>,
  isTab: (id: string) => boolean,
) {
  // An unknown id renders nothing — `pages[id]` is simply undefined, so no boundary catches
  // it and the operator gets a blank console with no active nav item. Treat anything that
  // isn't a real tab as "no route" and rewrite the URL to match what's on screen.
  // The first path segment is the tab; anything after it belongs to that tab (Docs uses it
  // to name the open section, so a doc page can be bookmarked and shared).
  const hashTab = () => {
    const raw = decodeURIComponent(location.hash.replace(/^#\/?/, '')).split('?')[0]
    const first = raw.split('/')[0]
    return isTab(first) ? first : ''
  }
  // Adopt the hash on first paint, so a bookmarked or shared link opens its page.
  useEffect(() => {
    const initial = hashTab()
    if (initial && initial !== tab) setTab(initial)
    else if (!initial) history.replaceState(null, '', '#/' + tab)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])
  // Publish tab changes without adding history noise for the initial adopt.
  useEffect(() => {
    if (hashTab() !== tab) history.pushState(null, '', '#/' + tab)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tab])
  // Back/Forward runs through the same unsaved-work guard as a nav click; if the operator
  // keeps editing, put the hash back so the URL never disagrees with the screen.
  useEffect(() => {
    const onPop = async () => {
      const next = hashTab()
      // An unrecognised hash resolves to '' — keep the screen where it is and rewrite the
      // URL, so a stale bookmark or a stray anchor never leaves the address bar describing
      // a page that isn't showing.
      if (!next) { history.replaceState(null, '', '#/' + tab); return }
      if (next === tab) return
      if (await guard('this page')) setTab(next)
      else history.pushState(null, '', '#/' + tab)
    }
    window.addEventListener('popstate', onPop)
    return () => window.removeEventListener('popstate', onPop)
  }, [tab, setTab, guard])
}

function Waiting({ children = 'Loading…' }: { children?: React.ReactNode }) {
  return <div className="loading" role="status"><span className="spinner" /> {children}</div>
}

export default function App() {
  // The desktop app runs several bots behind one console; this is which one it's showing
  // (unavailable — and so ignored — on a console a bot serves directly).
  const bots = useBots()
  const [setup, setSetup] = useState<'checking' | 'needed' | 'done'>('checking')
  const [setupInfo, setSetupInfo] = useState<SetupStatus | null>(null)
  // 'member' is a non-admin signed in to the member portal — a different session family
  // entirely (own table, own cookie), not a lesser console user.
  const [auth, setAuth] = useState<'loading' | 'in' | 'member' | 'out'>('loading')
  // Whether this session just finished setup, so sign-in arrives in the same frame.
  const fromSetup = useRef(false)
  const [me, setMe] = useState<any>(null)
  const [memberSession, setMemberSession] = useState<any>(null)
  const [tab, setTab] = useState('persona')
  const [guilds, setGuilds] = useState<Guild[] | null>(null)
  const [guild, setGuildState] = useState<string | null>(null)
  const [invite, setInvite] = useState<Invite | null>(null)
  const [tunnel, setTunnel] = useState<TunnelInfo | null>(null)
  const [settingsOpen, setSettingsOpen] = useState(false)
  const [settingsPane, setSettingsPane] = useState<SectionId | undefined>(undefined)
  // What Feedback opens with when a screen in the console sent the operator there.
  const [feedbackPrefill, setFeedbackPrefill] = useState<FeedbackPrefill | undefined>(undefined)
  // A blank reply's "Report this" button delivered a token to this tab. Held until a
  // session resolves, then handed to Feedback — which is the only thing that can redeem it.
  const [report, setReport] = useState('')
  const [isDev, setIsDev] = useState(false)
  const [standing, setStanding] = useState<{ status: string; message?: string; acknowledged?: boolean } | null>(null)
  const [warnDismissed, setWarnDismissed] = useState(false)
  // Below 860px the rail is a drawer rather than a column (see index.css).
  const [navOpen, setNavOpen] = useState(false)
  const [paletteOpen, setPaletteOpen] = useState(false)
  // The documentation's text, for the palette to search. Read the first time it opens.
  const [docs, setDocs] = useState<{ id: string; title: string; body: string }[]>([])
  useEffect(() => {
    if (paletteOpen && !docs.length) import('./docs').then((m) => setDocs(m.DOCS)).catch(() => {})
  }, [paletteOpen, docs.length])

  // Any 401 (e.g. the session was revoked because the account lost Manage Server)
  // drops straight back to the login screen, so a now-powerless page can't linger.
  useEffect(() => { setOnUnauthorized(() => setAuth('out')) }, [])

  // Closing the window is the third way to lose a draft, and the only one the browser
  // owns. The prompt text is the browser's, not ours — returnValue just has to be set.
  useEffect(() => {
    const onLeave = (e: BeforeUnloadEvent) => {
      // Drafts too: Escape and a backdrop click both prompt before binning an unsent report,
      // and closing the window — the one route that can't be undone — did not.
      if (!hasUnsavedChanges() && !hasDraft()) return
      e.preventDefault()
      e.returnValue = ''
    }
    window.addEventListener('beforeunload', onLeave)
    return () => window.removeEventListener('beforeunload', onLeave)
  }, [])

  // Opening a doc has to work whether or not the Docs page is already mounted: write the hash
  // (which is what a freshly-mounted Docs reads) *and* fire the event (which is what an
  // already-mounted one listens for). Dispatching alone raced the mount and silently landed
  // the reader on the first section.
  //
  // Declared here, above every early return: these are hooks, and a hook that runs only on
  // the renders that get past the loading gates is a different hook count than the render
  // before it — which React treats as fatal, not degraded. `goTab` is a plain function
  // defined further down; the ref is filled in there by assignment, which is not a hook.
  const goTabRef = React.useRef<(id: string) => Promise<void>>(async () => {})
  const openDoc = React.useCallback((id: string) => {
    history.pushState(null, '', '#/docs/' + id)
    void goTabRef.current('docs')
    window.dispatchEvent(new CustomEvent('olisar:goto-doc', { detail: id }))
  }, [])
  useEffect(() => {
    const onOpen = (e: Event) => openDoc((e as CustomEvent).detail)
    window.addEventListener('olisar:open-doc', onOpen)
    return () => window.removeEventListener('olisar:open-doc', onOpen)
  }, [openDoc])
  // The same for a Settings pane, e.g. Access's "Set a PIN" — the modal is App's to open.
  useEffect(() => {
    const onOpen = (e: Event) => { setSettingsPane((e as CustomEvent).detail); setSettingsOpen(true) }
    window.addEventListener('olisar:open-settings', onOpen)
    return () => window.removeEventListener('olisar:open-settings', onOpen)
  }, [])

  // The drawer covers the page but wasn't modal: the content behind stayed focusable and
  // the body still scrolled, so tabbing out of the drawer landed on controls the operator
  // couldn't see. The Settings modal gets this right through the Modal shell; the drawer
  // is hand-rolled, so it has to do the same work itself.
  useEffect(() => {
    if (!navOpen) return
    // Escape on a focused toast closes the toast, not the drawer under it.
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape' && !fromToasts(e)) setNavOpen(false) }
    const wide = window.matchMedia('(min-width: 861px)')
    const onWide = () => { if (wide.matches) setNavOpen(false) }
    const main = document.getElementById('console-main')
    // The topbar sits outside <main>, so inerting only the content left the hamburger
    // tabbable behind the open drawer — Tab walked out of the drawer onto a control it
    // covers. Everything that isn't the drawer goes inert.
    const topbar = document.querySelector<HTMLElement>('.topbar')
    // Where focus came from, so closing puts it back. Without this, Escape left focus on a
    // control inside a drawer that is now visibility:hidden and translated off-canvas, and
    // the next Tab resumed from an element nobody can see.
    const openedFrom = document.activeElement as HTMLElement | null
    if (main) main.inert = true
    if (topbar) topbar.inert = true
    const prevOverflow = document.documentElement.style.overflow
    document.documentElement.style.overflow = 'hidden'
    document.getElementById('console-nav')?.querySelector<HTMLElement>('button, [role="button"]')?.focus()
    window.addEventListener('keydown', onKey)
    wide.addEventListener('change', onWide)
    return () => {
      if (main) main.inert = false
      if (topbar) topbar.inert = false
      document.documentElement.style.overflow = prevOverflow
      window.removeEventListener('keydown', onKey)
      wide.removeEventListener('change', onWide)
      const back = openedFrom?.isConnected
        ? openedFrom
        : document.querySelector<HTMLElement>('[aria-label="Open navigation"]')
      restoreFocus(back)
    }
  }, [navOpen])

  // Landing from a blank reply's "Report this" button. Deliberately waits for a session:
  // signed out, the link lands on Login and the token sits in sessionStorage across the
  // Discord round trip, which is what lets one URL serve an admin and an ordinary member.
  // The member portal opens its own copy (see MemberPortal) — this branch is the console's.
  useEffect(() => {
    if (auth !== 'in') return
    const token = pendingReport()
    if (!token) return
    setReport(token)
    setSettingsPane('feedback')
    setSettingsOpen(true)
  }, [auth])

  useEffect(() => { preloadPages() }, [])

  // First-run gate: if the backend reports no config yet, show the setup wizard
  // before the normal Discord login. The desktop window opens while its bot is still starting:
  // the gateway holds this call until it's up, and answers 502 or 503 for one that's taking
  // very long, so ask again. If the call fails otherwise (e.g. an older backend), assume
  // configured and proceed.
  useEffect(() => {
    let again: ReturnType<typeof setTimeout> | undefined
    let gone = false
    const read = () => api.setupStatus()
      .then((s: SetupStatus) => { setSetupInfo(s); setSetup(s.configured ? 'done' : 'needed') })
      .catch((e: { status?: number }) => {
        if (e.status !== 502 && e.status !== 503) setSetup('done')
        else if (!gone) again = setTimeout(read, 1000)
      })
    void read()
    return () => { gone = true; clearTimeout(again) }
  }, [])

  // Routing is by SESSION, not by URL: the app is served by StaticFiles, so a hard refresh
  // on a path like /me would 404. If the console session is absent, try the member one
  // before falling through to the login screen — an ordinary member of a server Olisar is
  // in has a portal, just not a console.
  useEffect(() => {
    if (setup !== 'done') return
    api.me()
      .then((m) => { setBotName(m.bot_name); setMe(m); setAuth('in') })
      .catch(() => {
        // Most people who aren't signed in here are members, so their portal loads meanwhile.
        loadMember().catch(() => {})
        return api.memberSession()
          .then((s) => { setBotName(s.bot_name); setMemberSession(s); setAuth('member') })
          .catch(() => setAuth('out'))
      })
  }, [setup])

  // Remote-access (Tailscale Funnel) status, so the sidebar can surface the public
  // web link. Polled lightly since the operator can toggle it from the menu-bar tray.
  useEffect(() => {
    if (auth !== 'in') return
    // Refresh immediately when the funnel is toggled from Settings, so the sidebar
    // card flips on/off right away instead of waiting for the next poll.
    const pull = () => api.tunnelStatus().then(setTunnel).catch(() => {})
    window.addEventListener('olisar:tunnel-changed', pull)
    return () => window.removeEventListener('olisar:tunnel-changed', pull)
  }, [auth])
  usePoll(() => { api.tunnelStatus().then(setTunnel).catch(() => {}) }, 20000, auth === 'in')

  usePaletteHotkey(React.useCallback(() => setPaletteOpen(true), []))

  // ⌘S / Ctrl-S. Every page is built around Save and it was mouse-only; the browser's own
  // "save page" is meaningless inside an app whose whole contract is an explicit save.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key.toLowerCase() !== 's' || !(e.metaKey || e.ctrlKey)) return
      // Always consume it. Settings advertises ⌘S as a console shortcut, and returning
      // early on a page with nothing to save handed the key to the browser's Save-Page-As
      // dialog — the one outcome an operator pressing it here never wants.
      e.preventDefault()
      const save = currentPageActions().find((a) => a.id === 'save')
      if (save) save.run()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  const isTab = React.useCallback((id: string) => TAB_IDS.has(id) || (isDev && id === 'developer'), [isDev])

  // The operator: allowlisted, or an owner of the bot's Discord app. Authoring extension code
  // is theirs alone (everyone else just sees the toggles), and so are the API keys, which are
  // install-wide: Manage Server on one server shouldn't reach the keys every server runs on.
  const isOperator = me?.granted_via === 'allowlist'
  // `#/keys` stays a route, so an operator's bookmark survives the first paint, before who's
  // signed in is known. Anyone else who lands there is moved on once it is.
  useEffect(() => {
    if (me && !isOperator && tab === 'keys') setTab('persona')
  }, [me, isOperator, tab])


  // Declared here, above every early return: `useTabRouting` is a hook, and a hook called
  // only on the renders that get past the loading gates is a different hook count than the
  // render before it — which React treats as fatal rather than degraded.
  const leaveGuard = async (what: string) => {
    if (!hasUnsavedChanges()) return true
    // "Discard or stay" is a false choice: the operator's actual intent, almost always, is
    // to keep the work AND go. The page already publishes its save action, so offer it.
    const save = currentPageActions().find((a) => a.id === 'save')
    const r = await confirmDialog({
      title: 'You have unsaved changes',
      message: <>Leaving {what} discards them.</>,
      confirmLabel: 'Discard',
      cancelLabel: 'Keep editing',
      extraLabel: save ? 'Save and leave' : undefined,
      tone: 'warning',
    })
    if (r === 'extra' && save) {
      // Awaited: the operator picked the option that protects their work, and if the PUT
      // fails the dock that would show the error unmounts with the page. On failure, stay
      // put with the draft and the message intact.
      const ok = await save.run()
      if (ok === false) return false
      toast('Saved', 'success')
      return true
    }
    return r === true
  }
  useTabRouting(tab, setTab, leaveGuard, isTab)

  // Is this operator a whitelisted platform developer? Gates the Developer tab.
  useEffect(() => {
    if (auth !== 'in') { setIsDev(false); return }
    api.devStatus().then((d) => setIsDev(!!d?.is_developer)).catch(() => setIsDev(false))
  }, [auth])

  // Poll the operator's own moderation standing — a ban locks the console, a warning shows
  // once. Checked continuously (not just at login), so it takes effect within ~a poll.
  usePoll(() => { api.devStanding().then(setStanding).catch(() => {}) }, 20000, auth === 'in')

  // Waits for the bot list too: the saved server is remembered per bot (see guildKey).
  const adoptGuilds = (gs: Guild[]) => {
    setGuilds(gs)
    if (gs.length) {
      const saved = localStorage.getItem(guildKey(bots.activeId))
      const sel = gs.find((g) => g.id === saved)?.id ?? gs[0].id
      apiSetGuild(sel)
      setGuildState(sel)
      localStorage.setItem(LAST_GUILD_KEY, sel)
    }
  }
  useEffect(() => {
    if (auth !== 'in' || bots.loading) return
    api.guilds().then(adoptGuilds).catch(() => setGuilds([]))
  }, [auth, bots.loading, bots.activeId])  // eslint-disable-line react-hooks/exhaustive-deps

  // The link that adds the bot to another server, offered from the switcher and from the
  // "No servers yet" screen. Only asked for once signed in: it needs a console session.
  useEffect(() => {
    if (auth !== 'in') { setInvite(null); return }
    api.invite().then(setInvite).catch(() => setInvite(null))
  }, [auth, bots.activeId])

  // Bounced here by the OAuth callback because the Discord account isn't an admin of
  // any server Olisar is in. Takes precedence over the normal auth flow.
  if (new URLSearchParams(window.location.search).has('denied')) return <AccessDenied />
  // The bot on screen couldn't start. Everything below would just fail to reach it.
  if (bots.current?.state === 'failed') return <BotFailed bot={bots.current} />
  if (setup === 'checking' || bots.loading) return <Waiting />
  // Setup, the server panel and sign-in share the first-run frame (onboarding.tsx). Each is
  // returned as the same element at the same place, so the frame and its form stay mounted
  // from one to the next.
  if (setup === 'needed' && setupInfo) return <Onboarding sections={FIRST_RUN_SECTIONS}><PageBoundary page="Setup" frame={(error) => <Pane>{error}</Pane>}><Suspense fallback={<Pane>{null}</Pane>}><SetupWizard status={setupInfo} onDone={async () => {
    fromSetup.current = true
    // Re-read status so routing sees the just-saved config. A server-hosting setup (deploy /
    // reconnect) changes hosting_mode to 'server'; without this refresh, the stale mount-time
    // status still says local and we'd fall through to the local Discord login — which has no
    // client id in server mode and dead-ends at Discord's "Invalid form body".
    try { setSetupInfo(await api.setupStatus()) } catch { /* keep prior status */ }
    setSetup('done')
  }} /></Suspense></PageBoundary></Onboarding>
  // Server hosting: the bot lives on the operator's VM. This local install is the loopback
  // control panel (start/stop over SSH) — no Discord login, no local console.
  if (setup === 'done' && setupInfo?.hosting_mode === 'server') return <Onboarding sections={SERVER_SECTIONS}><PageBoundary page="Server" frame={(error) => <Pane>{error}</Pane>}><Suspense fallback={<Pane>{null}</Pane>}><ServerControlPanel /></Suspense></PageBoundary></Onboarding>
  // Straight after a local setup, the frame waits for sign-in with it rather than blanking.
  if (auth === 'loading') {
    return fromSetup.current
      ? <Onboarding sections={FIRST_RUN_SECTIONS}><Pane>{null}</Pane></Onboarding>
      : <Waiting />
  }
  // Ahead of Login and of the guild loading below: a member has no `api.guilds()` and would
  // otherwise sit on "Loading your servers…" forever.
  if (auth === 'member' && memberSession) {
    return (
      <PageBoundary page="Member portal" frame={(error) => <div className="login"><div className="box wide">{error}</div></div>}>
        <Suspense fallback={<Waiting />}>
          <MemberPortal
            session={memberSession}
            onSignOut={async () => { await api.logout(); setMemberSession(null); setAuth('out') }}
          />
        </Suspense>
      </PageBoundary>
    )
  }
  if (auth === 'out') return <Onboarding sections={FIRST_RUN_SECTIONS}><Login /></Onboarding>
  if (guilds === null) return <Waiting>Loading your servers…</Waiting>
  if (guilds.length === 0) return <NoServers username={me?.username} invite={invite} onFound={adoptGuilds} onLogout={async () => { await api.logout(); setAuth('out') }} />

  // Both `tab` and `guild` key a remount below, which throws away whatever the page was
  // holding. Ask first. Gated here rather than on the nav item because Docs reaches
  // setTab directly through its `tab:` deep links and would otherwise slip past.
  const goTab = async (id: string) => { if (id !== tab && await leaveGuard('this page')) setTab(id) }
  goTabRef.current = goTab

  const changeGuild = async (id: string) => {
    if (id === guild || !(await leaveGuard('this server'))) return
    apiSetGuild(id)
    localStorage.setItem(guildKey(bots.activeId), id)
    localStorage.setItem(LAST_GUILD_KEY, id)
    setGuildState(id)
  }
  const current = guilds.find((g) => g.id === guild) ?? guilds[0]



  const pages: Record<string, JSX.Element> = {
    persona: <Persona />,
    behavior: <Behavior />,
    messages: <Messages />,
    channels: <Channels />,
    access: <Access />,
    knowledge: <Knowledge serverName={current.name} operator={isOperator} />,
    members: <Members />,
    extensions: <Extensions isOperator={isOperator} />,
    ...(isOperator ? { keys: <ApiKeys /> } : {}),
    usage: <Usage onGo={isOperator ? goTab : undefined} />,
    docs: <Docs onNavigate={goTab} />,
    // Gated here, not only in the rail: the rail hides the item for non-developers, but the
    // route is reachable by typing the hash. The page is operator-tooling, so it renders the
    // ordinary not-found path instead.
    ...(isDev ? { developer: <Developer /> } : {}),
  }
  // The Developer tab only appears for whitelisted platform developers; Docs always sits
  // last in the rail, below Developer.
  // Everything above the rule configures this server; Developer and Docs don't. A hairline
  // rather than named groups — eleven items don't need taxonomy, but the two items that
  // aren't configuration shouldn't sit in the same run as the nine that are.
  const docsNav = { id: 'docs', label: 'Docs', ic: 'docs' as IconName, rule: true }
  const rail = isOperator ? NAV : NAV.filter((n) => n.id !== 'keys')
  const nav = isDev
    ? [...rail, { id: 'developer', label: 'Developer', ic: 'developer' as IconName, rule: true }, docsNav]
    : [...rail, docsNav]

  // Everything the rail can reach, plus the server switcher, plus whatever the page in
  // front of the operator is currently offering. A palette that can only do what the
  // always-visible rail does is a slower way to click something you can already see.
  const commands: Command[] = [
    ...currentPageActions().map((a) => ({
      id: 'action:' + a.id, label: a.label, group: 'This page', ic: 'bolt' as IconName,
      keywords: 'action save', run: a.run,
    })),
    ...nav.map((n) => ({
      id: 'tab:' + n.id, label: n.label, group: 'Page', ic: n.ic,
      // What the page actually contains, so a setting's own name finds its page.
      keywords: n.id + ' ' + (PAGE_KEYWORDS[n.id] ?? ''),
      run: () => { void goTab(n.id) },
    })),
    ...guilds.map((g) => ({
      id: 'guild:' + g.id, label: g.name, group: 'Server', ic: 'members' as IconName,
      keywords: 'switch server guild', run: () => { void changeGuild(g.id) },
    })),
    // Every settings pane and every documentation section, not just the eleven things the
    // rail already shows. An operator who types "quiet hours" should land somewhere, and
    // "Search" is a promise the palette has to keep.
    ...SETTINGS_SECTIONS.map((sec) => ({
      id: 'settings:' + sec.id, label: sec.label, group: 'Settings', ic: sec.ic,
      // "Feedback" is the pane's name, not what anyone types when something broke. The
      // palette matches whole phrases, so the phrases people type are written out.
      keywords: 'settings preferences ' + sec.id + (sec.id === 'feedback'
        ? ' · report a bug · report a problem · bug report · ask a question · contact the team · help · support'
        : ''),
      run: () => { setSettingsPane(sec.id); setSettingsOpen(true) },
    })),
    ...docs.map((d) => ({
      id: 'doc:' + d.id, label: d.title, group: 'Docs', ic: 'docs' as IconName,
      // The body is searchable but never displayed, so typing a phrase from a page finds it.
      keywords: d.id,
      body: d.body,
      run: () => openDoc(d.id),
    })),
  ]

  // A banned account is locked out of the console entirely (re-checked every poll).
  if (standing?.status === 'banned') {
    return <Banned message={standing.message} onLogout={async () => { await api.logout(); setAuth('out') }} />
  }

  return (
    <div className="shell">
      {/* ~16 controls sit between the top of the page and the content on every tab. */}
      {/* Moves focus rather than navigating: the router reads the hash as a tab id, so
          `href="#console-main"` left the URL at a tab that doesn't exist — a blank console
          with no active nav item and no route back. `<main>` takes tabindex="-1" below so
          the focus actually lands (Firefox and Safari won't focus a bare container). */}
      <a
        className="skip-link"
        href="#console-main"
        onClick={(e) => {
          e.preventDefault()
          const m = document.getElementById('console-main')
          m?.focus()
          m?.scrollIntoView({ block: 'start' })
        }}
      >
        Skip to content
      </a>
      {/* Narrow widths only — CSS hides it once the rail is back in the flow. */}
      <header className="topbar">
        <button className="ghost icon-btn sm" aria-label="Open navigation" aria-expanded={navOpen}
          aria-controls="console-nav" onClick={() => setNavOpen(true)}>
          <Icon.menu size={18} />
        </button>
        <img className="brand-logo" src="/logo.png" alt="" />
        <span className="name">Olisar</span>
      </header>
      <div className={'nav-backdrop' + (navOpen ? ' open' : '')} onClick={() => setNavOpen(false)} aria-hidden="true" />
      <aside id="console-nav" className={'sidebar' + (navOpen ? ' open' : '')}>
        {/* The rail scrolls in here rather than as a whole, so the sheet at its foot stays put. */}
        <div className="sidebar-scroll">
        {/* With more than one bot, the top of the rail says which one this is — and switches. */}
        {bots.bots.length > 1 ? (
          <BotMenu
            variant="rail"
            guard={() => leaveGuard('this bot')}
            onManage={() => { setSettingsPane('bots'); setSettingsOpen(true) }}
          />
        ) : (
          <div className="brand">
            <img className="brand-logo" src="/logo.png" alt="Olisar" />
            <div>
              <div className="name">Olisar</div>
              <div className="sub">Secure Console</div>
            </div>
          </div>
        )}

        <ServerMenu guilds={guilds} current={current} onPick={changeGuild} invite={invite} />
        {/* Keyed by server: another server is another list, and nothing from this one's
            (a step still folding away, a fetch in flight) may land on it. */}
        <GetStarted key={current.id} guild={current.id} tab={tab} onGo={goTab} storeKey={`olisar.getstarted.hidden:${bots.activeId}:${current.id}`} />
        <BillingNudge onGo={goTab} operator={isOperator} />

        {/* An accelerator nobody can discover isn't one. This is the only thing in the
            console that advertises the palette; it's also a real button, so the feature is
            reachable without knowing the chord at all. */}
        <button className="cmdk-hint" onClick={() => setPaletteOpen(true)}>
          <Icon.search size={14} />
          <span>Search</span>
          <kbd>⌘K</kbd>
        </button>

        <nav aria-label="Console sections">
        {nav.map((n, i) => {
          const Glyph = Icon[n.ic]
          const active = tab === n.id
          const firstAfterRule = (n as any).rule && !(nav[i - 1] as any)?.rule
          return (
            <React.Fragment key={n.id}>
            {firstAfterRule && <div className="nav-rule" role="separator" />}
            {/* A real anchor now that the tab lives in the hash: middle-click and
                open-in-new-tab work, the status bar shows where the row goes, and a screen
                reader hears a link in a nav rather than a button. The click is still
                intercepted so the unsaved-work guard runs — but a modified click (new tab,
                new window) is left to the browser, because it isn't leaving this page. */}
            <a
              className={'nav-item' + (active ? ' active' : '')}
              href={'#/' + n.id}
              data-tab={n.id}
              aria-current={active ? 'page' : undefined}
              onClick={(e) => {
                if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || e.button !== 0) return
                e.preventDefault()
                void goTab(n.id)
                setNavOpen(false)
              }}
            >
              <span className="ic"><Glyph size={18} weight={active ? 'Bold' : 'Linear'} /></span>
              {n.label}
            </a>
            </React.Fragment>
          )
        })}
        </nav>
        </div>
        <FootSheet
          me={me}
          tunnel={tunnel}
          onSettings={() => setSettingsOpen(true)}
          onLogout={async () => { await api.logout(); setAuth('out') }}
        />
      </aside>
      <FeedbackHost onOpen={(p) => { setFeedbackPrefill(p); setSettingsPane('feedback'); setSettingsOpen(true) }} />
      {settingsOpen && (
        <SettingsModal
          initialSection={settingsPane}
          report={report}
          prefill={feedbackPrefill}
          operator={isOperator}
          onClose={() => {
            setSettingsOpen(false); setSettingsPane(undefined); setFeedbackPrefill(undefined)
            // Closing the sheet is a decision about this report. Reopening Settings later
            // shouldn't drag it back, and neither should a reload.
            if (report) { clearPendingReport(); setReport('') }
          }}
        />
      )}
      <CommandPalette commands={commands} open={paletteOpen} onClose={() => setPaletteOpen(false)} />
      {standing?.status === 'warned' && !standing.acknowledged && !warnDismissed && (
        <WarnModal
          message={standing.message}
          onClose={async () => { setWarnDismissed(true); try { await api.devStandingAck() } catch { /* will reshow next poll */ } }}
        />
      )}
      {/* Keyed by guild so switching servers remounts the page and refetches its settings. */}
      <main key={guild ?? ''} id="console-main" tabIndex={-1} className={'main' + (tab === 'docs' ? ' docs-mode' : '')}>
        {isOperator && <PendingServers onApproved={() => { api.guilds().then(adoptGuilds).catch(() => {}) }} />}
        {/* Keyed by tab too, so moving to another page clears a failed one. */}
        <PageBoundary key={tab} page={nav.find((n) => n.id === tab)?.label ?? tab}><Suspense fallback={<Spinner />}>{pages[tab]}</Suspense></PageBoundary>
      </main>
    </div>
  )
}

function Login() {
  const form = useForm()
  const { openSettings } = useShell()
  // Straight from setup, sign-in slides in as the next screen.
  const arrived = useArrived()
  const [waiting, setWaiting] = useState(false)
  const pollRef = useRef<number | null>(null)
  // In the desktop app, OAuth must run in the system browser — a chromeless app window can
  // strand you on Discord's page with no way back, and embedded-webview OAuth is disallowed.
  const isDesktop = !!(window as any).olisar?.desktop

  useEffect(() => () => { if (pollRef.current) clearTimeout(pollRef.current) }, [])
  // One whole body: set up, and waiting to be signed into.
  useEffect(() => { form?.set(SHAPE.whole); form?.energy(waiting ? 0.5 : 0); form?.mood({}) }, [form, waiting])

  const startDesktopSignIn = () => {
    if (pollRef.current) clearTimeout(pollRef.current)
    const nonce = (crypto as any)?.randomUUID?.() ?? `${Date.now()}-${Math.random()}`
    // Opens in the system browser (main.js routes window.open(http…) to shell.openExternal).
    window.open(`${window.location.origin}/auth/login?desktop=${encodeURIComponent(nonce)}`, '_blank', 'noopener')
    setWaiting(true)
    const startedAt = Date.now()
    const poll = async () => {
      if (Date.now() - startedAt > 300_000) { setWaiting(false); return }  // give up after 5 min
      try {
        const r = await api.desktopClaim(nonce)
        if (r?.ok) { window.location.reload(); return }
        if (r?.denied) { window.location.href = `${window.location.origin}/?denied=role`; return }
      } catch { /* backend blip — keep polling */ }
      pollRef.current = window.setTimeout(poll, 1500)
    }
    pollRef.current = window.setTimeout(poll, 1500)
  }

  const cancel = () => {
    if (pollRef.current) { clearTimeout(pollRef.current); pollRef.current = null }
    setWaiting(false)
  }

  return (
    <Pane>
      <BotMenu variant="chip" onManage={() => openSettings('bots')} />
      <div className={'wiz-screen' + (arrived ? ' enter' : '')}>
        <h1>Olisar Secure Console</h1>
        {waiting ? (
          <>
            <p className="step-sub">Continue signing in with Discord in your browser, then come back here.</p>
            <div className="onb-actions">
              <button className="primary" onClick={startDesktopSignIn}>Reopen browser</button>
              <button className="ghost" onClick={cancel}>Cancel</button>
            </div>
          </>
        ) : (
          <>
            <p className="step-sub">Sign in with Discord. Only server admins can reach this console.</p>
            <div className="onb-actions">
              {isDesktop ? (
                <button className="btn-discord cta" onClick={startDesktopSignIn}>
                  <Icon.login size={18} weight="Bold" /> Continue with Discord
                </button>
              ) : (
                <a className="btn-discord cta" href={api.loginUrl()}>
                  <Icon.login size={18} weight="Bold" /> Continue with Discord
                </a>
              )}
            </div>
          </>
        )}
      </div>
    </Pane>
  )
}

function NoServers(props: { username?: string; invite: Invite | null; onFound: (gs: Guild[]) => void; onLogout: () => void }) {
  // Watched rather than left to a Reload button: the console opens the moment the bot joins.
  usePoll(() => api.guilds().then((gs: Guild[]) => { if (gs.length) props.onFound(gs) }), 4000)
  // A bot that never got into Discord never recorded its servers either, so this screen is
  // where a refused connection lands the operator, and "no servers" was the wrong reason.
  const [botErr, setBotErr] = useState<BotError | null>(null)
  // After a reconnect this screen stays, its button still working, until the bot is in and
  // its servers load. Letting go of it straight away flashed "No servers yet" and an Add to
  // Discord button for the few seconds that takes. `held` is the error it was showing.
  const [held, setHeld] = useState<BotError | null>(null)
  usePoll(() => api.botStatus().then((s: any) => {
    const refused = s?.error && (!s.running || s.error.retrying) ? s.error : null
    setBotErr(refused)
    // Refused again: say so, with the button live. Connected: its servers come in on the next
    // guild poll, which opens the console; only if none do is "no servers" the real reason.
    if (refused) setHeld(null)
    else if (s?.ready) setTimeout(() => setHeld(null), 6000)
  }), 5000)
  const canAdd = !!props.invite?.available
  const shown = botErr ?? held
  if (shown) {
    return (
      <div className="login">
        <div className="box">
          <ScreenCorners />
          <div className="mark warn"><Icon.warn size={26} weight="Bold" /></div>
          <h1>{botName()} can’t connect to Discord</h1>
          <BotProblem error={shown} pending={!botErr} onReconnected={() => { setHeld(shown); setBotErr(null) }} />
          <p className="login-foot">
            <button className="linklike" onClick={props.onLogout}>Log out</button>
          </p>
        </div>
      </div>
    )
  }
  return (
    <div className="login">
      <div className="box">
        <ScreenCorners />
        <div className="mark info"><Icon.add size={26} weight="Bold" /></div>
        <h1>No servers yet</h1>
        <p>
          You're signed in as <b>{props.username}</b>, but {botName()} isn't in any server where you have
          Manage Server. {canAdd ? 'Add it to one and this page opens the console.' : 'Ask its operator to add it to one.'}
        </p>
        <div className="login-actions">
          {canAdd && (
            <a className="btn-discord" href={props.invite!.url} target="_blank" rel="noreferrer">
              <DiscordLogo size={20} /> Add {botName()} to a server
            </a>
          )}
          <button className="ghost" onClick={props.onLogout}>
            <Icon.logout size={16} /> Log out
          </button>
        </div>
        <p className="login-foot">
          Still stuck?{' '}
          <FeedbackButton className="linklike" prefill={{
            category: 'Question',
            message: 'I\'m signed in to the Olisar console, but it says my bot isn\'t in any server where I have Manage Server.\n\nWhat I expected:\n',
          }}>Tell us</FeedbackButton>
        </p>
      </div>
    </div>
  )
}

// Bounced here by the OAuth callback (`/?denied=…`) because the signed-in Discord
// account isn't an admin of any server Olisar is in. Shown instead of a raw 403.
function AccessDenied() {
  return (
    <div className="login">
      <div className="box wide">
        {/* The server attaches no logs to feedback from a refused sign-in (none of this
            install's logs are theirs), so the gear's Feedback doesn't offer them either. */}
        <ScreenCorners noLogs />
        <div className="mark warn"><Icon.access size={26} weight="Bold" /></div>
        <h1>Access denied</h1>
        <p>
          The console is only for members with <b>Manage Server</b> on a server the bot is in.
        </p>
        <ul className="hint-list">
          <li>Ask a server admin to give you <b>Manage Server</b>, then sign in again.</li>
          <li>Have another account that's an admin? Sign in with that one.</li>
          <li>Just got the role, or just added the bot? Sign in again to refresh.</li>
        </ul>
        <a className="btn-discord" href={api.loginUrl()}>
          <Icon.login size={18} weight="Bold" /> Sign in again
        </a>
        {/* The three hints cover the usual causes. Someone who has Manage Server and is
            still refused has hit something none of them explain. */}
        <p className="login-foot">
          Still stuck?{' '}
          <FeedbackButton className="linklike" prefill={{
            category: 'Question',
            message: 'I can\'t get into the Olisar console. It says access denied.\n\nWhat I expected:\n',
            noLogs: true,
          }}>Tell us</FeedbackButton>
        </p>
      </div>
    </div>
  )
}

// Shown in place of the whole console when this account is banned from Olisar (a global
// moderation ban set by a platform developer; re-checked on every standing poll).
function Banned(props: { message?: string; onLogout: () => void }) {
  return (
    <div className="login">
      <div className="box wide">
        <ScreenCorners />
        <div className="mark warn"><Icon.ban size={26} weight="Bold" /></div>
        <h1>Account suspended</h1>
        <p>{props.message || 'This account has been banned from Olisar. If you think that’s a mistake, contact the Olisar team.'}</p>
        {/* The message tells them to contact the team; this is how. */}
        <div className="login-actions">
          <FeedbackButton className="login-contact" prefill={{ category: 'Question', message: 'About my suspended account:\n\n' }}>
            Contact the Olisar team
          </FeedbackButton>
          <button className="ghost" onClick={props.onLogout}><Icon.logout size={16} /> Log out</button>
        </div>
      </div>
    </div>
  )
}

// Servers someone else added the bot to (olisar/guild_approval.py). Until the operator
// approves one, the bot stays quiet there and its admins can't sign in to this console.
function PendingServers({ onApproved }: { onApproved: () => void }) {
  const [pending, setPending] = useState<Guild[]>([])
  const [busy, setBusy] = useState('')
  const load = () => api.pendingGuilds().then(setPending)
  usePoll(load, 60000)
  const decide = async (g: Guild, approve: boolean) => {
    setBusy(g.id)
    try {
      if (approve) await api.approveGuild(g.id)
      else await api.leaveGuild(g.id)
      toast(approve ? `Approved ${g.name}.` : `Left ${g.name}.`, 'success')
      if (approve) onApproved()
      await load()
    } catch (e: any) {
      toast(e?.message || (approve ? 'Couldn’t approve the server' : 'Couldn’t leave the server'), 'danger')
    } finally {
      setBusy('')
    }
  }
  if (!pending.length) return null
  return (
    <div className="pending-servers">
      {pending.map((g) => (
        <div key={g.id} className="callout warning">
          <span className="ic"><Icon.warn size={17} weight="Bold" /></span>
          <div className="callout-body">
            <div className="callout-title">{botName()} was added to {g.name}</div>
            It won’t answer there, and that server’s admins can’t sign in here, until you approve it.
            <div className="callout-actions">
              <button className="primary" disabled={!!busy} onClick={() => decide(g, true)}>
                {busy === g.id ? 'Working…' : 'Approve'}
              </button>{' '}
              <button disabled={!!busy} onClick={() => decide(g, false)}>Leave server</button>
            </div>
          </div>
        </div>
      ))}
    </div>
  )
}

// A one-time warning notice (acknowledged on close, so it doesn't reappear).
function WarnModal(props: { message?: string; onClose: () => void }) {
  const titleId = useId()
  return (
    <Modal className="import-modal" labelledBy={titleId} onClose={props.onClose}>
        <div className="settings-head"><h2 id={titleId}>A note from the Olisar team</h2></div>
        <div className="callout warning" style={{ marginTop: 4 }}>
          <span className="ic"><Icon.warn size={17} weight="Bold" /></span>
          <div className="callout-body">
            {props.message || 'Your account has received a warning. Please review the marketplace guidelines.'}
          </div>
        </div>
        <div className="import-foot"><button className="primary" onClick={props.onClose}>I understand</button></div>
    </Modal>
  )
}

// Server picker: a popup menu that always opens (even with a single server), instead of
// a native select that disables itself when there's only one option.
function ServerMenu({ guilds, current, onPick, invite }: { guilds: Guild[]; current: Guild; onPick: (id: string) => void; invite: Invite | null }) {
  const [open, setOpen] = useState(false)
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!open) return
    const onDoc = (e: MouseEvent) => { if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false) }
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') setOpen(false) }
    document.addEventListener('mousedown', onDoc)
    document.addEventListener('keydown', onKey)
    return () => { document.removeEventListener('mousedown', onDoc); document.removeEventListener('keydown', onKey) }
  }, [open])
  // Adding the bot somewhere else starts where the servers it's in are listed: open the
  // invite, or copy it for whoever manages the other server.
  const actions = invite?.available ? [
    { key: 'add', label: 'Add to a server', ic: Icon.add, run: () => { window.open(invite.url, '_blank', 'noopener'); setOpen(false) } },
    // The link goes in the failure toast, which stays up and can be selected, so it can
    // still be copied by hand.
    { key: 'copy', label: 'Copy invite link', ic: Icon.copy, run: async () => {
      setOpen(false)
      if (await copyText(invite.url)) toast('Invite link copied', 'success')
      else toast(`Couldn’t copy the invite link: ${invite.url}`, 'danger')
    } },
  ] : []
  // Roving focus starts on the server you're already on, so the list opens where you are.
  const optRefs = useRef<(HTMLButtonElement | null)[]>([])
  const [active, setActive] = useState(0)
  useEffect(() => {
    if (!open) return
    const i = Math.max(0, guilds.findIndex((g) => g.id === current.id))
    setActive(i)
    const t = setTimeout(() => optRefs.current[i]?.focus(), 0)
    return () => clearTimeout(t)
  }, [open, guilds, current.id])
  const icon = (g: Guild, cls = '') => (g.icon
    ? <img className={'server-icon ' + cls} src={g.icon} alt="" />
    : <div className={'server-icon ph ' + cls}>{(g.name || '?').slice(0, 1).toUpperCase()}</div>)
  return (
    <div className={'server-switch' + (open ? ' open' : '')} ref={ref}>
      {icon(current)}
      <button className="server-select-btn" onClick={() => setOpen((o) => !o)} aria-haspopup="menu" aria-expanded={open}>
        <span className="server-name">{current.name}</span>
        <Icon.chevron size={14} className="server-chev" />
      </button>
      {open && (
        // A list whose items are each independently tabbable is not the pattern: the arrow
        // keys did nothing and Tab walked through every server one at a time. Same roving
        // tabindex `Segmented` already implements — one stop for the whole list, arrows to
        // move within it. A menu rather than a listbox since it gained actions, the way the
        // bot switcher (BotMenu) holds its bots and then "Add a bot".
        <div
          className="server-menu"
          role="menu"
          aria-label="Switch server"
          onKeyDown={(e) => {
            const last = guilds.length + actions.length - 1
            let next = active
            if (e.key === 'ArrowDown') next = active >= last ? 0 : active + 1
            else if (e.key === 'ArrowUp') next = active <= 0 ? last : active - 1
            else if (e.key === 'Home') next = 0
            else if (e.key === 'End') next = last
            else return
            e.preventDefault()
            setActive(next)
            optRefs.current[next]?.focus()
          }}
        >
          {guilds.map((g, i) => (
            <button
              key={g.id}
              ref={(el) => { optRefs.current[i] = el }}
              role="menuitemradio"
              aria-checked={g.id === current.id}
              tabIndex={i === active ? 0 : -1}
              className={'server-menu-item' + (g.id === current.id ? ' on' : '')}
              onFocus={() => setActive(i)}
              onClick={() => { onPick(g.id); setOpen(false) }}
            >
              {icon(g, 'sm')}
              <span className="server-menu-name">{g.name}</span>
              {g.id === current.id && <Icon.check size={14} weight="Bold" className="server-menu-check" />}
            </button>
          ))}
          {actions.length > 0 && <div className="bot-menu-rule" role="separator" />}
          {actions.map((a, j) => {
            const i = guilds.length + j
            const Glyph = a.ic
            return (
              <button
                key={a.key}
                ref={(el) => { optRefs.current[i] = el }}
                role="menuitem"
                tabIndex={i === active ? 0 : -1}
                className="server-menu-item bot-menu-action"
                onFocus={() => setActive(i)}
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

type BotPowerState = 'unknown' | 'online' | 'holding' | 'stopping' | 'starting' | 'updating' | 'limited' | 'offline' | 'refused' | 'retrying'

// What the closed sheet shows for each state BotPower reports: a badge in DESIGN.md's Badge
// vocabulary, and how the sheet's edge lights up. No glow for a bot switched off or a state
// nobody knows, so the edge only speaks when there's something to say. Holding is still up,
// until the hold completes.
const BOT_BADGE: Record<BotPowerState, { tone: BadgeTone; glyph: BadgeGlyph; word: string; glow?: 'steady' | 'slide' | 'breathe' }> = {
  online: { tone: 'success', glyph: { icon: 'play-circle' }, word: 'Online', glow: 'steady' },
  holding: { tone: 'success', glyph: { icon: 'play-circle' }, word: 'Online', glow: 'steady' },
  starting: { tone: 'info', glyph: { busy: true }, word: 'Starting…', glow: 'slide' },
  updating: { tone: 'info', glyph: { busy: true }, word: 'Updating…', glow: 'slide' },
  stopping: { tone: 'info', glyph: { busy: true }, word: 'Stopping…', glow: 'slide' },
  limited: { tone: 'warning', glyph: { icon: 'danger-circle' }, word: 'Rate-limited', glow: 'breathe' },
  offline: { tone: 'warning', glyph: { icon: 'stop-circle' }, word: 'Offline' },
  refused: { tone: 'danger', glyph: { icon: 'close-circle' }, word: 'Can’t connect', glow: 'steady' },
  retrying: { tone: 'warning', glyph: { icon: 'danger-circle' }, word: 'Can’t reach Discord', glow: 'breathe' },
  unknown: { tone: 'neutral', glyph: { icon: 'minus-circle' }, word: 'Unknown' },
}

// How far a drag gives past either end, damped the way iOS damps an overscroll: less the
// further it's pulled, and never more than `max`.
const rubber = (x: number, max = 24) => (1 - 1 / (x * 0.55 / max + 1)) * max

// Bot power, the web link and the account, in a sheet at the foot of the rail. Laid out in
// the rail they took a third of its height, and at 800px they pushed Settings and Log out
// below the fold. Closed, the sheet is a grabber and the bot's status, which its edge lights
// up in the status's color; tap it or drag it up for the rest. It stays mounted while closed, so it slides rather than pops and the bot's
// status keeps polling.
function FootSheet({ me, tunnel, onSettings, onLogout }: {
  me: any; tunnel: TunnelInfo | null; onSettings: () => void; onLogout: () => void
}) {
  const [open, setOpen] = useState(false)
  const [bot, setBot] = useState<BotPowerState>('unknown')
  const badge = BOT_BADGE[bot]
  const layer = useRef<HTMLDivElement>(null)
  const sheet = useRef<HTMLDivElement>(null)
  const head = useRef<HTMLButtonElement>(null)
  const body = useRef<HTMLDivElement>(null)
  const bodyId = useId()
  const drag = useRef<{
    y: number; from: number; closed: number; offset: number
    v: number; lastY: number; lastT: number; scale: number; moved: boolean
  } | null>(null)
  // A drag ends in a click on the head, which would toggle the sheet straight back.
  const dragged = useRef(false)

  // Ahead of useInert, which blurs whatever had focus inside: closing hands focus back to
  // the head rather than dropping it on <body>.
  useLayoutEffect(() => {
    if (!open && body.current?.contains(document.activeElement)) head.current?.focus()
  }, [open])
  useInert(body, !open)

  // The light that runs while the bot starts or stops is a stretch of the border itself: a dash
  // of a stroke laid along the border's centerline, from the foot of the left side, around both
  // top corners, to the foot of the right. Being the line, it bends with the corners. The path
  // needs lengths, so it's traced from the glow's box (which covers the sheet's border), along
  // with its length for the dash, and traced again on a resize.
  const glow = useRef<HTMLSpanElement>(null)
  const haloId = 'foot-halo' + useId().replace(/:/g, '')
  useLayoutEffect(() => {
    const el = glow.current
    if (!el) return
    const trace = () => {
      const w = el.offsetWidth
      const cs = getComputedStyle(el)
      const h = 0.5  // half the 1px border
      const r = Math.max(h, parseFloat(cs.borderTopLeftRadius) || 0)
      const peek = parseFloat(cs.getPropertyValue('--foot-peek')) || 49
      const a = `A ${r - h} ${r - h} 0 0 1`
      el.style.setProperty('--glow-path',
        `path('M ${h} ${peek} L ${h} ${r} ${a} ${r} ${h} L ${w - r} ${h} ${a} ${w - h} ${r} L ${w - h} ${peek}')`)
      el.style.setProperty('--glow-len', String(2 * (peek - r) + Math.PI * (r - h) + (w - 2 * r)))
    }
    trace()
    const ro = new ResizeObserver(trace)
    ro.observe(el)
    return () => ro.disconnect()
  }, [])

  const onPointerDown = (e: React.PointerEvent<HTMLButtonElement>) => {
    dragged.current = false
    if (e.button !== 0 || !sheet.current) return
    const peek = parseFloat(getComputedStyle(sheet.current).getPropertyValue('--foot-peek')) || 0
    const closed = Math.max(1, sheet.current.offsetHeight - peek)
    const from = open ? 0 : closed
    drag.current = { y: e.clientY, from, closed, offset: from, v: 0, lastY: e.clientY, lastT: e.timeStamp, scale: uiScale(), moved: false }
    e.currentTarget.setPointerCapture(e.pointerId)
  }
  const onPointerMove = (e: React.PointerEvent) => {
    const d = drag.current
    if (!d || !sheet.current || !layer.current) return
    // The pointer moves in window pixels; the sheet was measured inside the zoomed root.
    const dy = (e.clientY - d.y) / d.scale
    if (!d.moved) {
      if (Math.abs(dy) < 4) return
      d.moved = true
      layer.current.dataset.dragging = ''
    }
    const raw = d.from + dy
    const off = raw < 0 ? -rubber(-raw) : raw > d.closed ? d.closed + rubber(raw - d.closed) : raw
    const dt = e.timeStamp - d.lastT
    if (dt > 0) d.v = 0.7 * ((e.clientY - d.lastY) / d.scale / dt) + 0.3 * d.v
    d.lastY = e.clientY; d.lastT = e.timeStamp; d.offset = off
    sheet.current.style.transform = `translateY(${off}px)`
    layer.current.style.setProperty('--foot-open', String(Math.min(1, Math.max(0, 1 - off / d.closed))))
  }
  const onPointerUp = (e: React.PointerEvent) => {
    const d = drag.current
    drag.current = null
    if (!d?.moved || !sheet.current || !layer.current) return
    dragged.current = true
    setTimeout(() => { dragged.current = false })
    // Where the sheet would come to rest at the speed it was let go, so a flick settles the
    // way it was thrown even short of halfway. Held still before letting go, it has none.
    const v = e.timeStamp - d.lastT > 80 ? 0 : d.v
    const rest = d.offset + v * 200
    // Cleared together with the class change, so the transition runs from where it was
    // dropped rather than from where it started.
    delete layer.current.dataset.dragging
    layer.current.style.removeProperty('--foot-open')
    sheet.current.style.transform = ''
    setOpen(rest < d.closed / 2)
  }

  return (
    <div ref={layer} className={'foot-layer' + (open ? ' open' : '')}>
      <div className="foot-scrim" aria-hidden="true" onPointerDown={() => setOpen(false)} />
      <div
        ref={sheet}
        className="foot-sheet"
        data-glow={badge.glow ? badge.tone : undefined}
        data-glow-motion={badge.glow}
        onKeyDown={(e) => {
          // Stopped here so the narrow-width rail, which also closes on Escape, stays open.
          if (e.key !== 'Escape' || !open) return
          e.stopPropagation()
          setOpen(false)
        }}
      >
        <button
          ref={head}
          className="foot-head"
          aria-expanded={open}
          aria-controls={bodyId}
          onPointerDown={onPointerDown}
          onPointerMove={onPointerMove}
          onPointerUp={onPointerUp}
          onPointerCancel={onPointerUp}
          onClick={() => { if (!dragged.current) setOpen((o) => !o) }}
        >
          <span className="foot-grabber" aria-hidden="true" />
          <span className="foot-status">
            <span className="ic" aria-hidden="true"><Icon.bolt size={18} /></span>
            <span className="foot-label">Bot</span>
            <Badge tone={badge.tone} {...badge.glyph}>{badge.word}</Badge>
          </span>
        </button>
        <span ref={glow} className="foot-glow" aria-hidden="true">
          <span className="foot-glow-in" />
          <svg className="foot-trace">
            <filter id={haloId} x="-50%" y="-200%" width="200%" height="500%">
              <feGaussianBlur stdDeviation="6" />
            </filter>
            <path className="foot-trace-halo" filter={`url(#${haloId})`} />
            <path className="foot-trace-tail" />
            <path className="foot-trace-core" />
          </svg>
        </span>
        <div ref={body} id={bodyId} className="foot-body">
          <BotPower onStatus={setBot} />
          <WebLink tunnel={tunnel} />
          <div className="who">
            Signed in as <b>{me?.username}</b>
            <br />
            <span className="muted">
              {me?.granted_via === 'allowlist' ? 'Allowlisted admin' : 'Manage-server admin'}
            </span>
          </div>
          <div className="foot-row">
            <button className="ghost" onClick={onSettings}>
              <Icon.settings size={16} /> Settings
            </button>
            <button className="ghost" onClick={onLogout}>
              <Icon.logout size={16} /> Log out
            </button>
          </div>
        </div>
      </div>
    </div>
  )
}

type BotState = {
  available: boolean; running: boolean; ready: boolean; can_power: boolean; error?: BotError | null
  /** While the VM's update script moves this install onto a release (olisar/updates.py). */
  updating?: { to: string } | null
}
const HOLD_MS = 1400  // press-and-hold duration to power the bot down (matches the CSS ring)

// Operator-only control to take the Discord bot offline (and back). Powering down is a
// deliberate press-and-hold — a ring fills around the button and only fires if you keep
// holding — so it can't be hit by accident. Powering on is a single tap.
function BotPower({ onStatus }: { onStatus?: (s: BotPowerState) => void }) {
  const [st, setSt] = useState<BotState | null>(null)
  const [phase, setPhase] = useState<'idle' | 'holding' | 'stopping' | 'starting'>('idle')
  const hold = useRef<number | null>(null)
  // Once we've seen a powerable bot, keep the card mounted — a transient poll during a
  // power cycle can momentarily report unavailable, which used to make the card vanish.
  const seen = useRef(false)
  // True while a hold-to-power-down is completing, so the release click that follows
  // doesn't immediately power the bot back on. (Declared up here — all hooks must run
  // before the early return below, or the hook order changes when the card appears.)
  const didPowerDown = useRef(false)

  const [exhausted, setExhausted] = useState(false)
  // No `.catch` here: usePoll counts consecutive rejections, and swallowing them was why
  // a dead backend could never be distinguished from a quiet one.
  const pull = () => api.botStatus().then((s: BotState) => setSt(s))
  // 5s is the right cadence while the operator is watching a power cycle land, but this ran
  // forever, on every tab, backgrounded or not — 12 requests a minute for a status dot.
  const poll = usePoll(pull, 5000)
  // "Online" isn't the whole truth: when every chat model is parked the bot is connected
  // and can't answer. One model cooling down is normal fallback — only surface the all-
  // models-gone case here (Usage still shows per-model cooldowns).
  usePoll(() => {
    api.getUsageLive()
      .then((d: any) => setExhausted(Boolean(d?.exhausted)))
      .catch(() => {})
  }, 15000)

  // Any admin gets the state; only the operator gets the switch. Waiting for a reply that
  // could power the bot left every other admin on "Bot status unknown" for good, although
  // /api/bot/status tells them whether it's running.
  if (st && st.available) seen.current = true
  const known = !!st && seen.current

  // The VM is being moved onto a release. The backend goes away partway through, and `st`
  // keeps this answer until it's back, so this holds through the restart as well.
  const updating = !!st?.updating
  const busy = phase === 'stopping' || phase === 'starting' || updating
  const online = !!st?.running && !!st?.ready && !busy
  // Discord or the network is down: the backend keeps signing in again until it gets through.
  const retrying = !!st?.running && !st.ready && !!st.error?.retrying && !busy
  const starting = phase === 'starting' || (!!st?.running && !st?.ready && !retrying && phase !== 'stopping')
  const offline = !st?.running && !busy

  // Up but every chat model is parked: connected and unable to answer. Amber, because it
  // clears on its own — neither healthy nor broken.
  const limited = online && exhausted
  const cls = phase === 'holding' ? 'holding' : phase === 'stopping' ? 'stopping'
    : updating ? 'updating' : retrying ? 'retrying' : starting ? 'starting' : limited ? 'limited' : online ? 'online' : 'offline'
  // Stopped on its own, not switched off: Discord refused it (intents, token) or it crashed.
  const refused = offline && !!st?.error
  const label = phase === 'holding' ? 'Keep holding…'
    : phase === 'stopping' ? 'Powering down…'
    : updating ? 'Updating…'
    : retrying ? 'Can’t reach Discord'
    : starting ? 'Starting up…'
    : limited ? 'Offline: rate-limited'
    : online ? 'Bot online'
    : refused ? 'Can’t connect' : 'Bot offline'

  // The sheet this sits in is closed most of the time, and its closed row carries this.
  const state: BotPowerState = !known ? 'unknown' : refused ? 'refused' : cls
  useEffect(() => { onStatus?.(state) }, [state])  // eslint-disable-line react-hooks/exhaustive-deps

  // Returning null deleted the bot-status control from the sidebar whenever the backend was
  // unreachable — the one moment an operator most wants to know the bot's state, answered by
  // an absence. Hold the row and say what is actually known.
  if (!st || !known) {
    return (
      <div className="botpower unknown" role="status">
        <span className="power-btn" aria-hidden="true"><Icon.bolt size={15} /></span>
        <div className="botpower-text">
          <div className="bp-status">Bot status unknown</div>
          {/* `stale` (two consecutive failures), not `seen` — gating the honest message on
              "we once had a good reading" meant a backend that was down at page load said
              "checking…" forever, which is exactly the dead-poll-as-idle-poll failure the
              design guide warns about. */}
          <div className="bp-hint">{poll.stale ? "can't reach the backend" : 'checking…'}</div>
        </div>
      </div>
    )
  }

  // Someone who can see the bot but not power it: the same row, with nothing to press.
  if (!st.can_power) {
    const note = updating ? `to ${st.updating?.to}`
      : retrying ? 'trying again'
      : refused ? 'the operator can reconnect it'
      : offline ? 'the operator can start it' : ' '
    return (
      <div className={'botpower readonly ' + cls + (refused ? ' refused' : '')} role="status">
        <span className="power-btn" aria-hidden="true">
          <svg className="power-ring" viewBox="0 0 44 44"><circle cx="22" cy="22" r="19" /></svg>
          <Icon.bolt size={17} weight="Bold" />
        </span>
        <div className="botpower-text">
          <div className="bp-status">{label}</div>
          <div className="bp-hint">{note}</div>
        </div>
      </div>
    )
  }

  const clearHold = () => { if (hold.current) { clearTimeout(hold.current); hold.current = null } }

  async function powerDown() {
    didPowerDown.current = true
    setPhase('stopping')
    try { setSt(await api.botPower(false)); toast('Bot powered down', 'neutral') }
    catch { toast('Couldn’t power down the bot', 'danger') }
    setPhase('idle'); pull()
  }
  async function powerUp() {
    setPhase('starting')
    // A bot Discord refused comes back through reconnect, which turns missing intents on
    // first; a plain power-on would just be refused again.
    if (st?.error) {
      try {
        const r = await api.botReconnect()
        setSt(r)
        if (r?.intents_missing?.length) {
          toast(`Turn on ${intentList(r.intents_missing)} in the Discord Developer Portal, then tap again.`, 'warning')
          setPhase('idle')
          return
        }
      } catch (e: any) {
        toast(e?.message || 'Couldn’t reconnect the bot', 'danger')
        setPhase('idle')
        return
      }
    } else {
      try { setSt(await api.botPower(true)) } catch (e: any) { toast(e?.message || 'Couldn’t start the bot', 'danger') }
    }
    // poll until the gateway connection is actually ready
    for (let i = 0; i < 25; i++) {
      await new Promise((r) => setTimeout(r, 700))
      const s = await api.botStatus().catch(() => null)
      if (s) { setSt(s); if (s.ready) { toast('Bot is online', 'success'); break } if (!s.running || s.error?.retrying) break }
    }
    setPhase('idle')
  }

  const startHold = () => {
    setPhase('holding')
    hold.current = window.setTimeout(() => { hold.current = null; powerDown() }, HOLD_MS)
  }
  const endHold = () => { clearHold(); setPhase((p) => (p === 'holding' ? 'idle' : p)) }
  const onPointerDown = () => { didPowerDown.current = false; if (online) startHold() }
  // The keyboard holds the same way. Enter and Space on an online bot fired a click, which
  // does nothing there, so powering down was out of reach without a pointer. Now the first
  // keydown starts the hold (a held key repeats; the repeats are ignored and must not click)
  // and letting go or leaving the button cancels it. Off or refused, the key still clicks.
  const holdKey = (e: React.KeyboardEvent) => e.key === ' ' || e.key === 'Enter'
  const onKeyDown = (e: React.KeyboardEvent) => {
    if (!holdKey(e)) return
    if (e.repeat) { e.preventDefault(); return }
    didPowerDown.current = false
    if (!online) return
    e.preventDefault()
    startHold()
  }
  const onKeyUp = (e: React.KeyboardEvent) => {
    if (!holdKey(e) || phase !== 'holding') return
    e.preventDefault()
    endHold()
  }
  const onClick = () => {
    if (didPowerDown.current) { didPowerDown.current = false; return }  // swallow the post-hold release
    if (offline || retrying) powerUp()
  }

  const hint = phase === 'holding' ? 'release to cancel'
    : updating ? `to ${st.updating?.to}`
    : limited ? 'hold to power down'
    : online ? 'hold to power down'
    : retrying ? 'retrying, tap to try now'
    : refused ? (st.error?.kind === 'intents' ? 'intents off, tap to fix' : 'tap to try again')
    : offline ? 'tap to power on' : ' '

  return (
    <div className={'botpower ' + cls + (refused ? ' refused' : '')}>
      <button
        className="power-btn"
        aria-label={online ? 'Power the bot down (press and hold)' : refused || retrying ? 'Reconnect the bot' : offline ? 'Power the bot on' : label}
        disabled={busy}
        onPointerDown={onPointerDown}
        onPointerUp={endHold}
        onPointerLeave={endHold}
        onPointerCancel={endHold}
        onKeyDown={onKeyDown}
        onKeyUp={onKeyUp}
        onBlur={endHold}
        onClick={onClick}
      >
        <svg className="power-ring" viewBox="0 0 44 44" aria-hidden="true">
          <circle cx="22" cy="22" r="19" />
        </svg>
        <Icon.bolt size={17} weight="Bold" />
      </button>
      <div className="botpower-text">
        <div className="bp-status">{label}</div>
        <div className="bp-hint">{hint}</div>
      </div>
    </div>
  )
}

// The public web address to reach this dashboard, surfaced in the sidebar. Only a
// real `https://…` (Tailscale Funnel) origin counts as a shareable web link; a plain
// loopback origin means remote access is off, so we show how to turn it on instead.
// What this server still needs before Olisar is any use in it, ticked off from what's saved
// and gone once the required steps are done. Setup can't do these: every channel starts off,
// so a server Olisar just joined ignores everyone until one is set to reply, and the Gemini
// key can be skipped during setup.
// How long a step finished on screen takes to play out and fold away (see .getstarted-row.leaving).
const STEP_LEAVE_MS = 1700

function GetStarted({ guild, tab, onGo, storeKey }: { guild: string; tab: string; onGo: (id: string) => void; storeKey: string }) {
  const [speaks, setSpeaks] = useState<boolean | null>(null)
  const [keys, setKeys] = useState<Record<string, { dashboard: boolean; env: boolean }> | null>(null)
  // A key with billing on makes images with Gemini, so it needs no Cloudflare account.
  const [geminiImages, setGeminiImages] = useState(false)
  const [hidden, setHidden] = useState(() => localStorage.getItem(storeKey) === '1')
  useEffect(() => { setHidden(localStorage.getItem(storeKey) === '1') }, [storeKey])
  // A step finished while the list is on screen plays out (ticked, struck through, grayed,
  // folded away) before it goes; one already done when the list loaded never shows at all.
  const [leaving, setLeaving] = useState<Set<string>>(new Set())
  const [gone, setGone] = useState<Set<string>>(new Set())
  const seen = useRef<Record<string, boolean> | null>(null)  // each step's done-ness, last read
  // Re-read on every page change and after every save: either can finish a step. Only on the
  // page change used to mean a save on Channels didn't register until you left Channels.
  const [saves, setSaves] = useState(0)
  useEffect(() => {
    const bump = () => setSaves((n) => n + 1)
    window.addEventListener('olisar:saved', bump)
    return () => window.removeEventListener('olisar:saved', bump)
  }, [])
  // A step's fold-away outlives the render that started it, so it's cleared when the list
  // goes (the list is keyed by server). Left running, a step finished just before switching
  // servers hid the same step on the next server 1.7 seconds later.
  const timers = useRef<number[]>([])
  useEffect(() => () => { timers.current.forEach(clearTimeout) }, [])
  useEffect(() => {
    let alive = true
    api.getChannels()
      .then((cs: any[]) => { if (alive) setSpeaks(cs.some((c) => c.mode === 'respond' || c.mode === 'both')) })
      .catch(() => {})
    api.getKeys().then((k: any) => { if (alive) setKeys(k) }).catch(() => {})
    api.getBilling()
      .then((b: any) => { if (alive) setGeminiImages(b?.tier === 'paid' && !!b?.gemini_images) })
      .catch(() => {})
    return () => { alive = false }
  }, [guild, tab, saves])

  const has = (f: string) => !!(keys?.[f]?.dashboard || keys?.[f]?.env)
  const items = speaks === null ? [] : [
    { key: 'channels', tab: 'channels', label: 'Choose reply channels', done: speaks, required: true },
    ...(keys ? [
      { key: 'gemini', tab: 'keys', label: 'Add a Gemini key', done: has('gemini_api_key'), required: true },
      { key: 'images', tab: 'keys', label: 'Turn on images', done: geminiImages || (has('cloudflare_account_id') && has('cloudflare_api_token')), required: false },
    ] : []),
  ]
  const doneState = items.map((i) => `${i.key}:${i.done ? 1 : 0}`).join(',')
  useEffect(() => {
    if (speaks === null) return
    const now: Record<string, boolean> = Object.fromEntries(items.map((i) => [i.key, i.done]))
    const before = seen.current
    seen.current = now
    // Open before and done now: finished on screen. Done the first time it's seen: done already.
    const finished = Object.keys(now).filter((k) => now[k] && before?.[k] === false)
    setGone((g) => {
      const next = new Set(g)
      for (const [k, done] of Object.entries(now)) {
        if (!done) next.delete(k)  // undone again, so back on the list
        else if (before?.[k] === undefined) next.add(k)
      }
      return next
    })
    if (!finished.length) return
    setLeaving((l) => new Set([...l, ...finished]))
    // Not cleared on re-render: the step has to finish going once it has started.
    timers.current.push(window.setTimeout(() => {
      setGone((g) => new Set([...g, ...finished]))
      setLeaving((l) => new Set([...l].filter((k) => !finished.includes(k))))
    }, STEP_LEAVE_MS))
  }, [doneState])  // eslint-disable-line react-hooks/exhaustive-deps

  const shown = items.filter((i) => !gone.has(i.key))
  const required = shown.filter((i) => i.required)
  if (hidden || !required.length) return null
  // The last required step is on its way out, so the whole list goes with it.
  const closing = required.every((i) => leaving.has(i.key))
  const hide = () => { localStorage.setItem(storeKey, '1'); setHidden(true) }
  return (
    <div className={'getstarted-fold' + (closing ? ' closing' : '')}>
      <div className="getstarted-clip">
        <div className="getstarted" role="region" aria-label="Get started">
          <div className="getstarted-head">
            <span className="weblink-label">Get started</span>
            <button className="ghost icon-btn sm" data-tip="Hide" aria-label="Hide the get started list" onClick={hide}>
              <CloseX size={14} />
            </button>
          </div>
          <ul>
            {shown.map((it) => (
              <li key={it.key} className={'getstarted-row' + (leaving.has(it.key) ? ' leaving' : '')}>
                <div className="getstarted-clip">
                  <button className={'getstarted-item' + (it.done ? ' done' : '')} onClick={() => onGo(it.tab)}>
                    <span className="getstarted-mark">{it.done && <CheckMark size={14} />}</span>
                    <span className="getstarted-label">{it.label}</span>
                    {!it.required && !it.done && <span className="getstarted-opt">Optional</span>}
                  </button>
                </div>
              </li>
            ))}
          </ul>
        </div>
      </div>
    </div>
  )
}

// What the Gemini key costs, said in the rail only when it matters: a free key that's out of
// requests for the day, with what billing would have cost, or a billed key near or past its
// budget. Its own slow poll; the foot sheet's is for the bot's state.
function BillingNudge({ onGo, operator }: { onGo: (id: string) => void; operator: boolean }) {
  const [live, setLive] = useState<{ tier: string | null; reset_at: string; chain: { state: string }[]; billing: Billing } | null>(null)
  usePoll(() => api.getUsageLive().then(setLive), 30000)
  if (!live?.billing) return null
  const b = live.billing
  const out = live.tier !== 'paid' && live.chain.length > 0 && live.chain.every((m) => m.state === 'spent')
  if (out) {
    return (
      <div className="weblink nudge" role="status">
        <span className="weblink-label">Out of requests</span>
        <span className="nudge-text">
          Back at {new Date(live.reset_at).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })}. With billing on, today would cost about {usd(b.today)}.
        </span>
        {operator && <a href={AI_STUDIO_KEYS} target="_blank" rel="noreferrer">Turn on billing</a>}
      </div>
    )
  }
  if (live.tier !== 'paid' || b.budget == null || (b.state !== 'warn' && b.state !== 'over')) return null
  const over = b.state === 'over'
  return (
    <div className="weblink nudge" role="status">
      <span className="weblink-label">{over ? 'Budget spent' : `Budget at ${Math.floor((b.month / b.budget) * 100)}%`}</span>
      <span className="nudge-text">
        {usd(b.month)} of {usd(b.budget)} this month.
        {over && (b.action === 'stop' ? ' No replies until next month.' : ' Replying on the cheapest model.')}
      </span>
      <button className="linklike" onClick={() => onGo('usage')}>See usage</button>
    </div>
  )
}

function WebLink({ tunnel }: { tunnel: TunnelInfo | null }) {
  const [copied, setCopied] = useState(false)
  if (!tunnel) return null

  const url = (tunnel.public_url || '').replace(/\/$/, '')
  const isWeb = /^https:\/\//.test(url)

  if (!isWeb) {
    // Local-only: no web link yet. Keep the hint tiny and only when remote access
    // is actually supported by this build (the Funnel helper is bundled).
    if (!tunnel.helper) return null
    return (
      <div className="weblink off">
        <span className="weblink-label">Web access off</span>
        <span className="weblink-hint">Turn it on under Settings → Remote access to get a shareable link.</span>
      </div>
    )
  }

  const host = url.replace(/^https:\/\//, '')
  const copy = async () => {
    if (!(await copyText(url))) { toast(`Couldn’t copy the link: ${url}`, 'danger'); return }
    setCopied(true)
    setTimeout(() => setCopied(false), 1600)
  }

  return (
    <div className="weblink">
      <div className="weblink-head">
        <span className="weblink-label">{tunnel.running ? 'Open from the web' : 'Reconnecting…'}</span>
      </div>
      <div className="weblink-row">
        <a href={url} target="_blank" rel="noreferrer" aria-label={`Open ${url} in a new tab`}>{host}</a>
        <button className="ghost icon-btn sm" onClick={copy} data-tip="Copy link" aria-label="Copy link">
          <CopyGlyph copied={copied} size={14} />
        </button>
      </div>
    </div>
  )
}
