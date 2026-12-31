// Access: which roles may use the bot, what asks for the PIN, and the member portal.

import { useEffect, useState } from 'react'
import { api } from '../api'
import { botName } from '../botname'
import { Icon } from '../icons'
import { confirmDialog, toast } from '../overlays'
import {
  Field, SaveDock, Section, Select, Spinner, Text, Toggle, useAsync, useEditable, useSaver,
} from '../ui'
import { PageHead, undoOf, Loading } from './page-parts'
import { RoleChip } from './role-chip'

const ACCESS_OPTS = [
  { value: 'open', label: 'open — no restriction' },
  { value: 'allow', label: 'allowed — only these roles' },
  { value: 'block', label: 'blocked — never' },
]

export function Access() {
  const ed = useEditable<any>(api.getConfig)
  const rolesQ = useAsync<any[]>(api.getRoles)
  const { data: roles, loading: lr } = rolesQ
  const [q, setQ] = useState('')
  const config = ed.data
  const setConfig = ed.setData
  const saver = useSaver(async () => {
    await api.putConfig({
      allowed_role_ids: ed.data.allowed_role_ids ?? [],
      blocked_role_ids: ed.data.blocked_role_ids ?? [],
    })
    ed.markSaved()
  })
  if (ed.loading || ed.error) return <Loading of={ed} what="access settings" />
  if (lr || !config) return <Spinner />

  const allowed: string[] = config.allowed_role_ids ?? []
  const blocked: string[] = config.blocked_role_ids ?? []
  const stateOf = (id: string) => (blocked.includes(id) ? 'block' : allowed.includes(id) ? 'allow' : 'open')
  const setState = (id: string, s: string) => {
    const a = new Set(allowed)
    const b = new Set(blocked)
    a.delete(id); b.delete(id)
    if (s === 'allow') a.add(id)
    if (s === 'block') b.add(id)
    setConfig({ ...config, allowed_role_ids: [...a], blocked_role_ids: [...b] })
  }

  const rows = roles ?? []
  const term = q.trim().toLowerCase()
  const shown = term ? rows.filter((r) => (r.name || r.role_id).toLowerCase().includes(term)) : rows

  // Channels has a per-filter bulk setter; Access — the page where one wrong row locks the
  // whole server out — had none, so restricting twenty roles meant twenty dropdowns. Acts on
  // exactly what the filter is showing, and says how many it touched.
  const setAll = (v: string) => {
    if (!v || !shown.length) return
    const a = new Set(allowed)
    const b = new Set(blocked)
    for (const r of shown) {
      const id = String(r.role_id)
      a.delete(id); b.delete(id)
      if (v === 'allow') a.add(id)
      if (v === 'block') b.add(id)
    }
    setConfig({ ...config, allowed_role_ids: [...a], blocked_role_ids: [...b] })
    const label = ACCESS_OPTS.find((o) => o.value === v)?.label ?? v
    toast(`Set ${shown.length} role${shown.length === 1 ? '' : 's'} to ${label}.`, 'neutral')
  }
  // Naming the roles, not just the state. Marking one role allowed silently flips the whole
  // server from open to locked, and the sentence that says so lived in a card ABOVE the rows
  // — scrolled away by the time you were changing row four, with no live region, so a
  // screen-reader user got no signal at all.
  const namesOf = (ids: string[]) =>
    ids.map((id) => rows.find((r: any) => String(r.role_id) === String(id))?.name).filter(Boolean).join(', ')
  const summary = allowed.length
    ? `Restricted — only ${namesOf(allowed) || `${allowed.length} role(s)`} and server admins can use ${botName()}. Everyone else is locked out.`
    : blocked.length
      ? `Open except ${namesOf(blocked) || `${blocked.length} blocked role(s)`} — everyone else can use ${botName()}.`
      : 'Open to everyone. No role restrictions are set.'
  const restrictive = allowed.length > 0

  return (
    <>
      <PageHead icon="access" title="Access" doc="access" sub={`Which roles can use ${botName()}. Server admins always can, and /privacy and /forget-me stay open to everyone.`} />
      <Section title="How access works">
        <div className="mode-legend">
          <div><span className="tag">allowed</span> if any role is marked allowed, only those roles (and admins) can use {botName()}</div>
          <div><span className="tag">blocked</span> these roles can never use {botName()} even if they also have an allowed role</div>
          <div><span className="tag">open</span> unset — this role adds no restriction</div>
        </div>
        <div className={'access-summary' + (restrictive ? ' restrictive' : '')} role="status">
          {restrictive && <Icon.warn size={15} weight="Bold" />}
          <span>{summary}</span>
        </div>
      </Section>
      <Section title={`Roles (${rows.length})`}>
        {/* An empty list and a failed request are different facts. This used to blame the
            bot for not having synced yet when the console simply never got an answer. */}
        {rolesQ.error ? (
          <Loading of={rolesQ} what="the roles" />
        ) : rows.length === 0 ? (
          <div className="empty">No roles synced yet. The bot populates this list shortly after it starts.</div>
        ) : (
          <>
            <div className="access-toolbar">
              <Text value={q} onChange={setQ} placeholder="Filter roles…" ariaLabel="Filter roles" />
              <Select
                className="chan-bulk"
                value=""
                onChange={setAll}
                ariaLabel={`Set all ${shown.length} shown role${shown.length === 1 ? '' : 's'} at once`}
                options={[{ value: '', label: `Set all ${shown.length}…` }, ...ACCESS_OPTS]}
              />
            </div>
            <div className="role-list">
            {shown.map((r) => (
              <div className="list-row" key={r.role_id}>
                <div className="grow rolename">
                  <div className="title"><RoleChip name={r.name} color={r.color} /></div>
                </div>
                <div className="role-ctl">
                  <Select value={stateOf(r.role_id)} options={ACCESS_OPTS} onChange={(v) => setState(r.role_id, v)}
                    ariaLabel={`Access for the ${r.name} role`} />
                </div>
              </div>
            ))}
            </div>
            {shown.length === 0 && <div className="empty">No roles match “{q}”.</div>}
          </>
        )}
      </Section>
      <PinActionsCard initial={config.pin_actions ?? []} />
      <MemberPortalCard config={config} reload={ed.reload} />
      <SaveDock dirty={ed.dirty} saver={saver} onReset={ed.reset} onUndo={undoOf(ed, saver)} />
    </>
  )
}

// What this server holds behind the tool PIN. The PIN is install-wide (Settings → Security);
// which actions ask for it is decided per server, next to who may use Olisar at all. Keys
// are olisar.toolpin.ACTIONS, and the API refuses one it doesn't know.
const pinActions = () => [
  { key: 'self_edit', label: `For ${botName()} to change its own settings` },
]

// Saves on toggle, like the portal switches below and for the same reason: turning the PIN
// off for something is a security decision, not something to ride along with a role edit.
function PinActionsCard({ initial }: { initial: string[] }) {
  const [on, setOn] = useState<string[]>(initial)
  const [pinSet, setPinSet] = useState<boolean | null>(null)
  const [busy, setBusy] = useState(false)

  // Re-read when Settings → Security sets or removes the PIN, so the warning below doesn't
  // outlive the thing it's warning about.
  useEffect(() => {
    const pull = () => { api.getPin().then((p: any) => setPinSet(!!p.is_set)).catch(() => {}) }
    pull()
    window.addEventListener('olisar:pin-changed', pull)
    return () => window.removeEventListener('olisar:pin-changed', pull)
  }, [])

  const write = async (key: string, v: boolean) => {
    if (!v && !(await confirmDialog({
      title: `Let ${botName()} change its settings without the PIN?`,
      message: `Anyone with Manage Server on this server, and the operator, could rewrite its persona, behavior and knowledge from Discord.`,
      confirmLabel: 'Turn off',
      tone: 'danger',
    }))) return
    const next = v ? [...new Set([...on, key])] : on.filter((k) => k !== key)
    setBusy(true)
    try { await api.putConfig({ pin_actions: next }); setOn(next) }
    catch (e: any) { toast(e?.message || 'Couldn’t save that', 'danger') }
    finally { setBusy(false) }
  }

  return (
    <Section title="Require the PIN">
      {pinSet === false && on.length > 0 && (
        <div className="callout warning">
          <span className="ic"><Icon.warn size={17} weight="Bold" /></span>
          <div className="callout-body">
            No PIN is set, so {botName()} refuses these until one is.{' '}
            <button
              className="linklike"
              onClick={() => window.dispatchEvent(new CustomEvent('olisar:open-settings', { detail: 'security' }))}
            >Set a PIN</button>
          </div>
        </div>
      )}
      {pinActions().map((a) => (
        <Field key={a.key} label={a.label}>
          <Toggle value={on.includes(a.key)} disabled={busy} onChange={(v) => write(a.key, v)} />
        </Field>
      ))}
    </Section>
  )
}

// The member portal's two switches. They save on toggle rather than joining the page's
// SaveDock: the dock belongs to the role grid above, and burying "let every member of this
// server see what I store about them" inside an unrelated Save is not a decision anyone
// should make by accident.
function MemberPortalCard({ config, reload }: { config: any; reload: () => void }) {
  const [busy, setBusy] = useState(false)
  const remote = !!config.remote_access_configured
  const on = !!config.member_portal_enabled

  const write = async (body: Record<string, boolean>, question?: string) => {
    if (question && !(await confirmDialog({ title: question, confirmLabel: 'Turn on' }))) return
    setBusy(true)
    try { await api.putConfig(body); reload() }
    catch (e: any) { toast(e?.message || 'Couldn’t save that', 'danger') }
    finally { setBusy(false) }
  }

  return (
    <Section
      title="Member portal"
      hint={`A page where any member of this server can see, correct, export and delete what ${botName()} has stored about them. They see only their own data.`}
    >
      {!remote && (
        <div className="callout warning">
          <span className="ic"><Icon.warn size={17} weight="Bold" /></span>
          <div className="callout-body">
            <button
              className="linklike"
              onClick={() => window.dispatchEvent(new CustomEvent('olisar:open-settings', { detail: 'remote' }))}
            >Turn on remote access</button> first. The console is only reachable from this machine
            until then, so members would have no address to open.
          </div>
        </div>
      )}
      <Field label="Open the portal" desc="Members have access to the portal to view stats and change their privacy settings.">
        <Toggle
          value={on} disabled={busy || !remote} ariaLabel="Open the member portal"
          onChange={(v) => write({ member_portal_enabled: v })}
        />
      </Field>
      <Field
        label="Show each member their impression"
        desc={`The characterization ${botName()} writes about someone from their messages. It can be unflattering or wrong.`}
      >
        <Toggle
          value={!!config.member_portal_show_persona} disabled={busy || !on}
          ariaLabel="Show each member their impression"
          onChange={(v) => write(
            { member_portal_show_persona: v },
            v ? `Let members read the impression ${botName()} wrote about them?` : undefined,
          )}
        />
      </Field>
    </Section>
  )
}
