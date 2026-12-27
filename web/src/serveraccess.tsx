import { useEffect, useId, useRef, useState, type KeyboardEvent as ReactKeyboardEvent, type ReactNode } from 'react'
import { api } from './api'
import { reportBody } from './feedback'
import { Icon } from './icons'
import { shake, useForm } from './onboarding'
import { FeedbackButton } from './settings'
import { Cb, CopyText, DisclosureChev, PubkeyBox, usePubkey } from './setup-parts'
import { Field, Segmented, Text } from './ui'

// Reaching a server over SSH: where it is, how Olisar signs in, and what checking it found.
// The Deploy step, Connect to existing server, the panel's Reconnect and the Move dialog all
// use this one set of fields, so a server that turns Olisar away explains itself the same way
// on each. `useServerAccess` holds the values and the answer; `ServerAccess` draws them.

export type Platform = 'linux' | 'macos' | 'windows'
export type ServerTarget = { host: string; user: string; port: number; password: string }

/** What /check answers, and the part of it a refused deploy, connect or move also carries. */
export type ServerCheck = {
  ok?: boolean
  stage?: string
  error?: string
  needs_password?: boolean
  /** A command to run on the server that gets past the problem without the password. */
  fix?: string
  /** Known before signing in, so a refusal has it with no `machine`. */
  platform?: Platform
  machine?: { platform?: Platform; os: string; arch: string; docker: string; free_gb: number } | null
  will?: string[]
  /** Things about the server to know before running a bot on it, each a sentence. */
  notes?: string[]
  bots?: number
  host?: string
  user?: string
  port?: number
}

/** A deploy turned away by the checks it starts with, rather than one that failed installing. */
export const turnedAway = (r: ServerCheck | null | undefined) => !!r && !r.ok && !!(r.needs_password || r.fix || r.stage)

export const platformOf = (r: ServerCheck) => r.platform || r.machine?.platform

type FieldName = 'host' | 'user' | 'port' | 'password'
type SignIn = 'password' | 'key'
type Result =
  | { ok: true; check: ServerCheck; user: string }
  /** `asks`: nothing is wrong yet, the server wants the password. `acted`: a deploy, connect
   *  or move failed, rather than a check or an empty field, so it can be reported. */
  | { ok: false; error: string; fix: string; platform?: Platform; password: boolean; asks: boolean; acted: boolean }

/** `user@host:port`, `ssh://user@host:port` or `[v6]:port`, taken apart. A plain address comes
 *  back as just its host. */
export function splitAddress(raw: string): { host: string; user?: string; port?: string } {
  let s = raw.trim()
  if (/^ssh:\/\//i.test(s)) s = s.slice(6).replace(/[/?#].*$/, '')
  let user: string | undefined
  const at = s.lastIndexOf('@')
  if (at >= 0) {
    user = s.slice(0, at).split(':')[0] || undefined  // ssh:// allows user:password@
    s = s.slice(at + 1)
  }
  const m = /^\[([^\]]+)\](?::(\d+))?$/.exec(s) || /^([^:]+):(\d+)$/.exec(s)
  return { host: m ? m[1] : s, user, port: m?.[2] }
}

/** A server's address as one string, with the port only when it isn't SSH's own. */
export function serverAt(host: string, port?: number): string {
  if (!host || !port || port === 22) return host
  return host.includes(':') ? `[${host}]:${port}` : `${host}:${port}`
}

const portOf = (s: string) => (/^\d{1,5}$/.test(s.trim()) && +s >= 1 && +s <= 65535 ? +s : 0)

export function useServerAccess({ user: firstUser = '', botId }: { user?: string; botId?: string } = {}) {
  const uid = useId()
  const form = useForm()
  const idOf = (f: FieldName) => `${uid}${f}`
  const [v, setV] = useState({ host: '', user: firstUser, port: '22', password: '' })
  const [signIn, setSignIn] = useState<SignIn>('password')
  /** Which command adds the key there: Windows keeps keys elsewhere, and isn't reached by `sh`.
   *  The operator says, until a check has found out. */
  const [windows, setWindows] = useState(false)
  const learn = (r: ServerCheck) => { const p = platformOf(r); if (p) setWindows(p === 'windows') }
  /** The parts a form can keep folded away, and brings out when one of them is the problem. */
  const [open, setOpen] = useState({ signIn: false, login: false })
  const [checking, setChecking] = useState(false)
  const [result, setResult] = useState<Result | null>(null)
  const [flagged, setFlagged] = useState<FieldName | null>(null)
  // Where focus goes once what just changed has rendered: the field at fault.
  const [aim, setAim] = useState<{ at: FieldName; shake: boolean } | null>(null)
  useEffect(() => {
    if (!aim) return
    document.querySelector<HTMLInputElement>(`[data-field="${idOf(aim.at)}"]`)?.focus()
    if (aim.shake) shake(form, idOf(aim.at))
  }, [aim])  // eslint-disable-line react-hooks/exhaustive-deps

  // Only the latest check's answer lands, and none does once a field has been edited.
  const seq = useRef(0)
  const forget = () => { seq.current++; setChecking(false); setResult(null); setFlagged(null) }

  const set = (patch: Partial<typeof v>) => { setV((o) => ({ ...o, ...patch })); forget() }
  const choose = (s: SignIn) => {
    if (s === signIn) return
    setSignIn(s)
    set({ password: '' })
  }

  /** Moves a user and port typed into the address to their own fields. */
  function split(raw = v.host): typeof v {
    const got = splitAddress(raw)
    const next = { ...v, host: got.host, user: got.user ?? v.user, port: got.port ?? v.port }
    if (next.host !== v.host || next.user !== v.user || next.port !== v.port) set(next)
    return next
  }

  function refuse(at: FieldName, error: string) {
    setResult({ ok: false, error, fix: '', password: false, asks: false, acted: false })
    setFlagged(at)
    if (at !== 'host') setOpen((o) => ({ ...o, login: true }))
    setAim({ at, shake: true })
    return null
  }

  /** The server to act on, or null after pointing at the field that stops it. */
  function target(): ServerTarget | null {
    const now = split()
    forget()
    if (!now.host) return refuse('host', 'Enter the server’s address.')
    if (!now.user.trim()) return refuse('user', 'Enter the user Olisar signs in as.')
    const port = portOf(now.port)
    if (!port) return refuse('port', 'Enter a port from 1 to 65535.')
    return { host: now.host, user: now.user.trim(), port, password: signIn === 'password' ? now.password : '' }
  }

  /** Shows why a check, deploy, connect or move was refused. */
  function fail(r: ServerCheck, acted = true) {
    learn(r)
    const password = !!r.needs_password
    const given = signIn === 'password' && !!v.password
    setResult({
      ok: false, error: r.error || 'Couldn’t connect to the server.', fix: r.fix || '', platform: platformOf(r),
      password, asks: password && !given, acted,
    })
    if (!password) return
    setSignIn('password')
    setOpen((o) => ({ ...o, signIn: true }))
    if (given) setFlagged('password')
    setAim({ at: 'password', shake: given })
  }

  async function check() {
    if (checking) return
    const t = target()
    if (!t) return
    const n = ++seq.current
    setChecking(true)
    let r: ServerCheck
    try {
      r = await (botId ? api.botCheckServer(botId, t) : api.serverCheck(t))
    } catch (e: any) {
      r = { ok: false, error: e?.message }
    }
    if (n !== seq.current) return
    setChecking(false)
    if (r.host) setV((o) => ({ ...o, host: r.host!, user: r.user || o.user, port: String(r.port || o.port) }))
    if (!r.ok) return fail(r, false)
    learn(r)
    setResult({ ok: true, check: r, user: r.user || t.user })
  }

  return {
    v, set, split, signIn, choose, windows, setWindows, open, setOpen, checking, result, flagged, idOf, botId,
    check, target, fail, clear: forget,
    /** Fills the fields in: a server already known, from the panel or another bot. */
    load: (s: { host: string; user: string; port: number }) => {
      setV({ host: s.host, user: s.user, port: String(s.port), password: '' })
      setOpen({ signIn: false, login: false })
      forget()
    },
    /** Drops the password. Called as soon as the thing it was typed for has worked. */
    done: () => setV((o) => ({ ...o, password: '' })),
  }
}
export type ServerAccessState = ReturnType<typeof useServerAccess>

/** Enter in a text field presses the screen's primary button. */
export const onEnter = (run: () => void) => (e: ReactKeyboardEvent) => {
  const el = e.target as HTMLElement
  if (e.key !== 'Enter' || e.nativeEvent.isComposing || e.defaultPrevented || !el.matches('input')) return
  e.preventDefault()
  run()
}

export function ServerAccess({ s, kind = 'own', verb, busy, report, folded, userHint, sshHelp }: {
  s: ServerAccessState
  /** `cloud`: a server from a provider, which takes the key when it's created, so only its
   *  address is asked for and the rest is behind a disclosure. */
  kind?: 'own' | 'cloud'
  /** How the line about what will change starts: "Deploying", "Moving the bot". */
  verb: string
  /** The deploy, connect or move itself is running. */
  busy: boolean
  /** What a report about a failed deploy, connect or move opens with. */
  report?: string
  /** The server most likely has the key already, so how to sign in starts folded away. */
  folded?: boolean
  userHint?: string
  /** For a server that may be new to this: how to turn SSH on where it's off by default. */
  sshHelp?: boolean
}) {
  const cloud = kind === 'cloud'
  const pk = usePubkey(cloud || (s.signIn === 'key' && (!folded || s.open.signIn)), s.botId)

  const region = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!s.result) return
    // A frame later: focusing the field at fault scrolls too, and would cut this one short.
    const f = requestAnimationFrame(() => showArrival(region.current?.lastElementChild))
    return () => cancelAnimationFrame(f)
  }, [s.result])

  const address = (
    <Text field={s.idOf('host')} invalid={s.flagged === 'host'} value={s.v.host} mono
      onChange={(host) => s.set({ host })}
      onBlur={() => { s.split() }}
      onPaste={(e) => {
        // Pasted over nothing, or over everything: `sam@host:2222` fills all three fields.
        const el = e.currentTarget, text = e.clipboardData.getData('text')
        if (el.selectionStart !== 0 || el.selectionEnd !== el.value.length) return
        const got = splitAddress(text)
        if (got.host === text.trim()) return
        e.preventDefault()
        s.split(text)
      }}
      placeholder={cloud ? 'e.g. 203.0.113.9' : '192.168.1.20 or server.example.com'} />
  )
  const userPort = (
    <div className="srv-login">
      <Field label="User">
        <Text field={s.idOf('user')} invalid={s.flagged === 'user'} value={s.v.user} mono
          onChange={(user) => s.set({ user })} placeholder={userHint ?? (cloud ? 'ubuntu' : 'e.g. admin')} />
      </Field>
      <Field label="Port">
        <Text field={s.idOf('port')} invalid={s.flagged === 'port'} value={s.v.port} mono inputMode="numeric"
          onChange={(port) => s.set({ port })} placeholder="22" />
      </Field>
    </div>
  )
  const signIn = <SignInChoice s={s} pk={pk} />
  return (
    <div className="srv-access">
      {cloud ? (
        <>
          <Field plain label="SSH public key — paste this when creating the VM" desc="The matching private key never leaves this machine.">
            <PubkeyBox state={pk} />
          </Field>
          <Field label="VM public IP address" desc="From the instance's details page.">{address}</Field>
          <Fold title="User and port" hint={`${s.v.user || 'ubuntu'}, ${s.v.port || '22'}`} open={s.open.login} onOpen={(login) => s.setOpen((o) => ({ ...o, login }))}>{userPort}</Fold>
          {s.open.signIn && <div className="wiz-appear"><Field label="Password" desc={PASSWORD_USE}><PasswordInput s={s} /></Field></div>}
        </>
      ) : (
        <>
          <Field label="Address">{address}</Field>
          {sshHelp && <SshHelp />}
          {userPort}
          {folded
            ? <Fold title="How Olisar signs in" hint="If its SSH key isn’t on the server" open={s.open.signIn} onOpen={(signIn) => s.setOpen((o) => ({ ...o, signIn }))}>{signIn}</Fold>
            : <Field plain label="How Olisar signs in">{signIn}</Field>}
        </>
      )}
      <div className="srv-check">
        {/* aria-disabled rather than disabled, so the button keeps focus while it checks. */}
        {!cloud && (
          <button type="button" aria-disabled={s.checking || busy} onClick={() => { if (!s.checking && !busy) void s.check() }}>
            Check connection
          </button>
        )}
        <div className="srv-result" role="status" ref={region}>
          {s.checking && <span className="check-line wiz-appear"><span className="spinner" /> Checking…</span>}
          {s.result?.ok && <Ready r={s.result} verb={verb} />}
          {s.result && !s.result.ok && <ServerProblem {...s.result} report={report} />}
        </div>
      </div>
    </div>
  )
}

const PASSWORD_USE = 'Used once to add Olisar’s SSH key and set up the server. Not saved.'

function PasswordInput({ s, label, describedBy }: { s: ServerAccessState; label?: string; describedBy?: string }) {
  return (
    <Text type="password" field={s.idOf('password')} invalid={s.flagged === 'password'} value={s.v.password}
      onChange={(password) => s.set({ password })} ariaLabel={label} describedBy={describedBy}
      placeholder={s.v.user.trim() ? `Password for ${s.v.user.trim()}` : 'Password for this user'} />
  )
}

function SignInChoice({ s, pk }: { s: ServerAccessState; pk: ReturnType<typeof usePubkey> }) {
  const note = useId()
  return (
    <>
      <Segmented className="deploy-seg" ariaLabel="How Olisar signs in" value={s.signIn} onChange={s.choose}
        options={[{ value: 'password', label: 'Password' }, { value: 'key', label: 'SSH key' }]} />
      {s.signIn === 'password' ? (
        // Outside the Field above, whose label names the choice rather than this input.
        <div className="srv-password">
          <PasswordInput s={s} label="Password" describedBy={note} />
          <p className="desc" id={note}>{PASSWORD_USE}</p>
        </div>
      ) : <KeyCommand s={s} pk={pk} />}
    </>
  )
}

// Off unless someone has turned it on, on both. Most Linux servers have it on already.
function SshHelp() {
  return (
    <details className="srv-ssh">
      <summary><DisclosureChev />On a Mac or Windows PC, turn on SSH first</summary>
      <dl>
        <div><dt>Mac</dt><dd>In System Settings → General → Sharing, turn on Remote Login.</dd></div>
        <div><dt>Windows</dt><dd>In Settings → System → Optional features, add OpenSSH Server. Then in Services, set OpenSSH SSH Server to Automatic and start it.</dd></div>
      </dl>
    </details>
  )
}

// The command that adds this app's key. It names the server, so there's nothing right to copy
// until the address and user are in: the box says so in its place, at the same height.
function KeyCommand({ s, pk }: { s: ServerAccessState; pk: ReturnType<typeof usePubkey> }) {
  const command = pk.pubkey ? keyCommand(s.v.host, s.v.user, s.v.port, pk.pubkey, s.windows) : ''
  if (pk.err) return <PubkeyBox state={pk} />
  return (
    <>
      <Field plain label="Server’s system">
        <Segmented className="deploy-seg srv-system" ariaLabel="Server’s system" value={s.windows ? 'windows' : 'unix'} onChange={(v) => s.setWindows(v === 'windows')}
          options={[{ value: 'unix', label: 'Mac or Linux' }, { value: 'windows', label: 'Windows' }]} />
      </Field>
      <Cb file="Run in a terminal on this computer" code={command || (pk.pubkey ? 'Enter the address and user first.' : 'generating…')} off={!command} />
      {pk.pubkey && <div className="srv-key-only"><CopyText text={pk.pubkey} label="Copy only the key" /></div>}
    </>
  )
}

/** '' unless every part is something a shell reads as plain text. Double quotes outside, so it
 *  also runs from PowerShell and cmd. For a Mac or Linux, the command the server's shell runs: the
 *  first `echo` ends a file whose last line has no newline, which would otherwise take the key
 *  onto the end of the key before it. */
export function keyCommand(rawHost: string, rawUser: string, rawPort: string, pubkey: string, windows = false): string {
  const got = splitAddress(rawHost)
  const host = got.host, user = (got.user ?? rawUser).trim(), port = portOf(got.port ?? rawPort)
  const key = pubkey.trim().replace(/\s+/g, ' ')
  if (!/^[A-Za-z0-9:][A-Za-z0-9.:%_-]*$/.test(host) || !/^[\p{L}\p{N}_][\p{L}\p{N}._@+ -]*$/u.test(user)) return ''
  if (!port || !/^[A-Za-z0-9+/=@._ -]+$/.test(key)) return ''
  // A Windows account's name can have a space or an accent in it.
  const at = /^[\w.@+-]+$/.test(user) ? `${user}@${host}` : `"${user}@${host}"`
  if (windows) return `ssh -p ${port} ${at} "powershell -NoProfile -NonInteractive -OutputFormat Text -EncodedCommand ${encoded(windowsKeyScript(key))}"`
  const keys = '~/.ssh/authorized_keys'
  return `ssh -p ${port} ${at} "mkdir -p ~/.ssh && chmod 700 ~/.ssh && echo >> ${keys} && echo ${key} >> ${keys} && chmod 600 ${keys}"`
}

/** The same for Windows. Its SSH server reads an administrator's keys from one file for all of
 *  them, and ignores that file if anyone but administrators and the system can open it. Those
 *  two are named by their SDDL letters, since Windows translates the group's name. */
export const windowsKeyScript = (key: string) => [
  "$ErrorActionPreference='Stop';$ProgressPreference='SilentlyContinue'",
  `$k='${key}'`,
  "$admin=[Security.Principal.WindowsIdentity]::GetCurrent().Groups.Value -contains 'S-1-5-32-544'",
  "$d=if($admin){\"$env:ProgramData\\ssh\"}else{\"$env:USERPROFILE\\.ssh\"}",
  "$f=if($admin){\"$d\\administrators_authorized_keys\"}else{\"$d\\authorized_keys\"}",
  '$null=[IO.Directory]::CreateDirectory($d)',
  "$t=if([IO.File]::Exists($f)){[IO.File]::ReadAllText($f)}else{''}",
  '$nl=[string][char]10',
  'if(($t.Split([char]10)|%{$_.Trim()}) -notcontains $k){if($t -and !$t.EndsWith($nl)){$k=$nl+$k};[IO.File]::AppendAllText($f,$k+$nl)}',
  "if($admin){$a=New-Object Security.AccessControl.FileSecurity;$a.SetSecurityDescriptorSddlForm('O:BAD:P(A;;FA;;;BA)(A;;FA;;;SY)');[IO.File]::SetAccessControl($f,$a)}",
].join('\n')

/** What PowerShell's -EncodedCommand takes: UTF-16LE in base64, which no shell on the way there
 *  reads anything into. The script is ASCII. */
const encoded = (script: string) => btoa([...script].map((c) => c + '\0').join(''))

const and = (l: string[]) => (l.length < 2 ? l.join('') : `${l.slice(0, -1).join(', ')} and ${l[l.length - 1]}`)

/** What will change on the server, in words. Linux gets Docker; a Mac or a Windows PC gets a
 *  service, and the two never mix. Letting a user run Docker is as good as making
 *  them root, so that line says so. */
export function changes(will: string[], user: string, verb: string): string {
  const has = (w: string) => will.includes(w)
  const does = [
    ...(has('install_docker') ? ['installs Docker'] : has('start_docker') ? ['starts Docker'] : []),
    ...(has('install_compose') ? ['installs Docker Compose'] : []),
  ]
  if (has('start_at_boot')) does.push('adds a service that starts Olisar when the server starts up')
  if (has('keep_awake')) does.push('keeps the server awake while the bot is on')
  const group = has('docker_group')
  if (group) does.push(`lets ${user} use ${does.length === 1 && !has('install_compose') ? 'it' : 'Docker'}`)
  if (!does.length) return ''
  return `${verb} ${has('keep_awake') ? does.join(', and ') : and(does)}${group ? `, which gives ${user} root-level control of the server` : ''}.`
}

function Ready({ r, verb }: { r: Extract<Result, { ok: true }>; verb: string }) {
  const m = r.check.machine
  const facts = m ? [m.os, m.arch, m.docker && (m.platform ?? 'linux') === 'linux' && `Docker ${m.docker}`, m.free_gb >= 0 && `${Math.round(m.free_gb)} GB free`].filter(Boolean) : []
  const will = changes(r.check.will || [], r.user, verb)
  const notes = r.check.notes || []
  return (
    <>
      <span className="check-line ok wiz-appear"><Icon.check size={14} weight="Bold" aria-hidden /> Connected</span>
      {(facts.length > 0 || will || notes.length > 0) && (
        <div className="srv-found wiz-appear" data-arrival>
          {facts.length > 0 && <p>{facts.join(' · ')}</p>}
          {will && <p className="srv-will">{will}</p>}
          {notes.map((n) => <p key={n}>{n}</p>)}
        </div>
      )}
    </>
  )
}

/** Why a server turned Olisar away: the reason, then the command that fixes it there. */
export function ServerProblem({ error, fix, platform, password, asks, acted, report }: {
  error: string; fix?: string; platform?: Platform; password?: boolean; asks?: boolean; acted?: boolean; report?: string
}) {
  return (
    <div className="srv-problem wiz-appear" data-arrival>
      <div className="err-block">
        <div className={asks ? 'srv-ask' : 'err'}>{error}</div>
        {acted && report && !password && !fix && (
          <FeedbackButton className="" prefill={{ category: 'Bug report', logs: true, message: reportBody(report, error) }}>
            Report a problem
          </FeedbackButton>
        )}
      </div>
      {fix && <Cb file={`${password ? 'Or run' : 'Run'} on the server${platform === 'windows' ? ' as administrator' : ''}`} code={fix} />}
    </div>
  )
}

// A native disclosure whose open state the form can also set, so a field inside it can be
// brought out when it's the one at fault.
function Fold({ title, hint, open, onOpen, children }: {
  title: string; hint: string; open: boolean; onOpen: (open: boolean) => void; children: ReactNode
}) {
  return (
    <details className="disclosure" open={open} onToggle={(e) => onOpen(e.currentTarget.open)}>
      <summary><DisclosureChev /><span className="disclosure-title">{title}</span><span className="disclosure-hint">{hint}</span></summary>
      <div className="disclosure-body">{children}</div>
    </details>
  )
}

/** Brings something that just arrived into view, if it landed below the fold. */
export function showArrival(el: Element | null | undefined) {
  const smooth = !window.matchMedia('(prefers-reduced-motion: reduce)').matches
  el?.scrollIntoView({ block: 'nearest', behavior: smooth ? 'smooth' : 'auto' })
}
