import React, { Suspense, useEffect, useId, useRef, useState, type ReactNode } from 'react'
import { api } from './api'
import { Icon, CloseX } from './icons'
import { lazyPage } from './lazypage'
import { Modal, confirmDialog, promptDialog, toast } from './overlays'
import { Area, Badge, Field, Num, SaveBar, SaveDock, Section, Segmented, Select, Spinner, Text, Toggle, hasUnsavedChanges, useAsync, useDirtyGuard, useDraft, useEditable, usePoll, useSaver } from './ui'
import { KeyField, removeKey, type KeyStatus } from './pages/key-fields'
import { PageHead, undoOf, Loading } from './pages/page-parts'

// ── Extensions ───────────────────────────────────────────────────────────────
// A schema-driven settings form: renders whatever fields an extension declares in
// its manifest's settingsSchema and saves them. (Replaces the bespoke welcome panel;
// enable/disable now lives on the extension's toggle, settings save on their own.)
function SettingsForm(props: { extKey: string; schema: any }) {
  const fields: any[] = props.schema?.fields ?? []
  const needsChannels = fields.some((f) => f.type === 'channel')
  const { data: chans } = useAsync<any[]>(needsChannels ? api.getChannels : (() => Promise.resolve([])), [props.extKey])
  const q = useAsync<any>(() => api.getExtensionSettings(props.extKey), [props.extKey])
  const loaded = q.data
  const [vals, setVals] = useState<Record<string, any>>({})
  const [init, setInit] = useState(false)
  // This form is not useEditable-backed, so it has to join the dirty registry by hand.
  // Without it, the enable toggle one card up was guarded and the values typed into this
  // one were not — the same page losing work through one control and protecting it through
  // the other.
  const base = useRef('')
  useEffect(() => {
    if (loaded && !init) { const v = { ...(loaded.settings || {}) }; base.current = JSON.stringify(v); setVals(v); setInit(true) }
  }, [loaded, init])
  useDirtyGuard(() => init && JSON.stringify(vals) !== base.current)
  const saver = useSaver(async () => {
    await api.putExtensionSettings(props.extKey, vals)
    base.current = JSON.stringify(vals)
  })
  const set = (k: string, v: any) => setVals((p) => ({ ...p, [k]: v }))
  const chanOpts = [{ value: '', label: '— pick a channel —' }, ...((chans ?? []).map((c: any) => ({ value: String(c.channel_id), label: '#' + (c.name || c.channel_id) })))]
  if (!fields.length) return null
  // Never render an editable form over state that was never read. The error was destructured
  // away and the bar was live from the first render, so a failed GET showed a form full of
  // blanks and "Save settings" PUT `{}` over the stored row — replacing the extension's
  // configured channel and values with nothing, having told the operator nothing. This file
  // states the rule twelve hundred lines up: an empty list and a failed request are different
  // facts.
  if (q.loading || q.error || !init) {
    return <Section title="Settings"><Loading of={q} what="these settings" /></Section>
  }
  return (
    <Section title="Settings">
      {fields.map((f) => (
        <Field key={f.key} label={f.label || f.key} desc={f.desc} wide={f.type === 'textarea'}>
          {f.type === 'channel' ? <Select value={String(vals[f.key] ?? '')} onChange={(v) => set(f.key, v)} options={chanOpts} />
            : f.type === 'textarea' ? <Area value={String(vals[f.key] ?? '')} onChange={(v) => set(f.key, v)} rows={3} />
            : f.type === 'number' ? <Num value={Number(vals[f.key] ?? 0)} onChange={(v) => set(f.key, v)} />
            : f.type === 'toggle' ? <Toggle value={!!vals[f.key]} onChange={(v) => set(f.key, v)} />
            : <Text value={String(vals[f.key] ?? '')} onChange={(v) => set(f.key, v)} />}
        </Field>
      ))}
      <SaveBar saver={saver} label="Save settings" variant="secondary" />
    </Section>
  )
}

// The detail panel for one selected extension: what it is, what it adds, its
// capabilities, its enable toggle, and (for operators) a way into the code.
// Plain-English labels for the capability strings, shown on the import-consent screen
// and the detail panel so an operator knows what they're granting.
const PERM_LABELS: Record<string, string> = {
  fetch: 'Make web requests to any public URL',
  'kb.write': 'Add sources to the knowledge base',
  'glossary.write': 'Add glossary / memory facts',
  kv: 'Use its own private key-value storage',
  settings: 'Read its own settings',
  'discord.reply': 'Reply in Discord',
  'discord.modal': 'Show pop-up forms (modals)',
  'discord.components': 'Use buttons and select menus',
  'discord.send': 'Post messages to your channels (no @mentions)',
  'model.generate': 'Generate text with your AI model (uses your quota)',
}

// Risk-score band → CSS class, matching the consent screen's colour cues.
function riskClass(score: number): string {
  if (score >= 70) return 'danger'
  if (score >= 31) return 'warn'
  return 'ok'
}
export function permLabel(p: string): string {
  if (p.startsWith('secret:')) return `Use the “${p.slice(7)}” secret key`
  return PERM_LABELS[p] || p
}

async function downloadOlx(key: string) {
  const doc = await api.exportAuthoring(key)
  const blob = new Blob([JSON.stringify(doc, null, 2)], { type: 'application/json' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = `${doc.id}-${doc.version}.olx`
  document.body.appendChild(a)
  a.click()
  a.remove()
  URL.revokeObjectURL(url)
}

function ExtensionDetail(props: { e: any; isOperator?: boolean; onToggle: (k: string, v: boolean) => void; onEdit: (k: string) => void; onUpdate?: (k: string) => void; mkt?: any; pub?: any; onPublished?: () => void }) {
  const { e, mkt, pub } = props
  const tools: string[] = e.tools ?? []
  const commands: string[] = e.commands ?? []
  const perms: string[] = e.permissions ?? []
  const requested: string[] = e.requested_permissions ?? []
  const ungranted = requested.filter((p) => !perms.includes(p))
  const secretKeys = perms.filter((p) => p.startsWith('secret:')).map((p) => p.slice(7)).filter((k) => k in EXTENSION_KEYS)
  const marketplace = e.origin === 'marketplace'
  const imported = e.origin === 'imported'
  const fromElsewhere = marketplace || imported
  // Publishable = locally-authored (not a built-in, not something installed from elsewhere).
  const publishable = e.editable && (!e.origin || e.origin === 'local')
  // Already live on the marketplace under this bot's handle (from /marketplace/published).
  const isPublished = publishable && !!pub
  const [reporting, setReporting] = useState(false)
  // Publish flow: open the scan modal, run the review-only endpoint, then show pass/blocked.
  const [reviewing, setReviewing] = useState(false)
  const [reviewResult, setReviewResult] = useState<any>(null)
  const [publishing, setPublishing] = useState(false)
  const ref = e.marketplace_ref

  const startReview = async () => {
    setReviewResult(null); setReviewing(true)
    try {
      setReviewResult(await api.marketplaceReview(e.key))
    } catch (err: any) {
      setReviewing(false)
      toast('Scan failed: ' + err.message, 'danger')
    }
  }

  const publishToMarketplace = async () => {
    if (publishing) return
    try {
      const info = await api.marketplacePublisher()
      if (!info.registered) {
        const handle = (await promptDialog({
          title: 'Choose a publisher handle',
          message: 'Your marketplace namespace: 2 to 64 characters, a-z 0-9 _ -.',
          prompt: { placeholder: 'handle' },
          confirmLabel: 'Register',
        }))?.trim()
        if (!handle) return
        await api.marketplaceRegister(handle)
      }
    } catch (err: any) { toast('Publish failed: ' + err.message, 'danger'); return }
    await startReview()
  }

  // Push the current local source to an already-published extension. The registry never
  // changes a published version, so edited source has to ship under a new version number;
  // say so up front instead of running the minute-long review only to be refused.
  const pushUpdate = async () => {
    if (publishing) return
    if (pub && !pub.version_is_new && pub.has_changes) {
      toast(`v${pub.local_version} is already published. Bump the version in your code to push this update.`, 'warning')
      return
    }
    await startReview()
  }

  // Clicked from the "pass" screen — ship it (the server re-reviews as the gate). The modal
  // closes immediately and the publish runs behind a sticky toast carrying Stop: the server
  // re-runs the review before shipping, which takes about a minute, and a modal that can't be
  // dismissed for a minute reads as a hang. Stop aborts the request, and the server drops the
  // review rather than pushing to the registry.
  const confirmPublish = async () => {
    if (publishing) return
    setReviewing(false)
    setReviewResult(null)
    setPublishing(true)
    const ctrl = new AbortController()
    let stopped = false
    const status = toast(
      `Publishing ${e.key} v${e.version} — running the security review. This can take a minute.`,
      'info',
      {
        sticky: true,
        busy: true,
        action: {
          label: 'Stop',
          onClick: () => {
            stopped = true
            ctrl.abort()
            toast('Publish cancelled — nothing was pushed to the marketplace.', 'neutral')
          },
        },
      },
    )
    try {
      const r = await api.marketplacePublish(e.key, { signal: ctrl.signal })
      status.dismiss()
      // Stop lost the race — the registry already has it. Say so rather than leaving the
      // cancellation notice standing: this is a public publish, and believing it was stopped
      // when it wasn't is the one wrong answer here.
      if (stopped) toast(`Too late to stop — ${r.id} v${r.version} was already published.`, 'warning')
      else toast(`Published ${r.id} v${r.version} to the marketplace.`, 'success')
      props.onPublished?.()
    } catch (err: any) {
      status.dismiss()
      // Stop already said its piece; the AbortError that follows is not a second failure.
      if (stopped || err?.name === 'AbortError') return
      const d = err?.detail
      if (d && typeof d === 'object' && d.code === 'cancelled') {
        toast(d.message || 'Publish cancelled — nothing was pushed to the marketplace.', 'neutral')
      } else if (d && typeof d === 'object' && d.code === 'risk_blocked') {
        // Re-open the scan modal on the verdict — it was closed when the publish started, and
        // the readout is the whole reason the operator gets to see why it was refused.
        setReviewResult({ ...d, blocked: true, review_available: true })  // server caught it after all
        setReviewing(true)
      } else if (d && typeof d === 'object' && d.code === 'review_unavailable') {
        setReviewResult({ review_available: false, blocked: false, message: d.message })  // quota died mid-flow
        setReviewing(true)
      } else {
        toast('Publish failed: ' + err.message, 'danger')
      }
    } finally { setPublishing(false) }
  }
  return (
    <>
      <div className="ext-detail-body">
        <div className="ext-dhead">
          <div className="grow">
            <div className="ext-dtitle">{e.name}</div>
            <div className="ext-chips">
              <Badge icon="hashtag-circle">{e.category}</Badge>
              {marketplace
                ? <Badge icon="global">Marketplace</Badge>
                : imported
                  ? <Badge icon="round-arrow-down">Imported</Badge>
                  : e.editable
                    ? <Badge icon="user-circle">Custom</Badge>
                    : <Badge icon="star-circle">Built-in</Badge>}
              {e.user_modified && <Badge icon="code-circle">Edited</Badge>}
              {isPublished && <Badge tone="info" icon="round-arrow-right-up">Published</Badge>}
              {isPublished && pub.has_changes && <Badge tone="warning" icon="danger-circle">Unpublished changes</Badge>}
              {mkt?.update_available && <Badge tone="info" icon="round-arrow-up">Update available</Badge>}
              {mkt?.yanked && <Badge tone="warning" icon="slash-circle">Removed from marketplace</Badge>}
              {e.enabled
                ? <Badge tone="success" icon="check-circle">Enabled</Badge>
                : <Badge icon="minus-circle">Disabled</Badge>}
            </div>
          </div>
          <div className="ext-dactions">
            {props.isOperator && marketplace && mkt?.update_available && (
              <button onClick={() => props.onUpdate?.(e.key)}>Update to v{mkt.latest_version}</button>
            )}
            {props.isOperator && publishable && !isPublished && (
              <button className="ghost" onClick={publishToMarketplace} disabled={publishing}>
                {publishing ? <><span className="spinner" /> Publishing…</> : 'Publish'}
              </button>
            )}
            {props.isOperator && isPublished && pub.has_changes && (
              <button onClick={pushUpdate} disabled={publishing}>
                {publishing ? <><span className="spinner" /> Publishing…</> : 'Push update'}
              </button>
            )}
            {props.isOperator && isPublished && !pub.has_changes && (
              <button className="ghost" onClick={pushUpdate} disabled={publishing}>
                {publishing ? <><span className="spinner" /> Publishing…</> : 'Re-publish'}
              </button>
            )}
            {props.isOperator && e.has_code && (
              <button className="ghost icon-btn" onClick={() => downloadOlx(e.key).catch((err) => toast('Export failed: ' + err.message, 'danger'))} data-tip="Export .olx" aria-label="Export extension"><Icon.upload size={16} /></button>
            )}
            {props.isOperator && e.has_code && (
              <button className="ghost icon-btn" onClick={() => props.onEdit(e.key)} data-tip="Edit code" aria-label="Edit extension code"><Icon.edit size={16} /></button>
            )}
            {props.isOperator && marketplace && ref && (
              <button className="danger icon-btn sm" data-tip="Report this extension" onClick={() => setReporting(true)} aria-label="Report"><Icon.flag size={15} /></button>
            )}
            <Toggle value={e.enabled} onChange={(v) => props.onToggle(e.key, v)} ariaLabel={`Enable ${e.name}`} />
          </div>
        </div>
        {reporting && ref && (
          <ReportModal target={{ namespace: ref.namespace, name: ref.name, version: ref.version, id: e.key }} onClose={() => setReporting(false)} />
        )}
        {reviewing && (
          <PublishReviewModal
            subject={`${e.key} · v${e.version}`}
            result={reviewResult}
            onPublish={confirmPublish} onClose={() => { setReviewing(false); setReviewResult(null) }}
          />
        )}

        <div className="ext-desc">{e.description || 'No description provided.'}</div>
        {fromElsewhere && (
          <div className="ext-prov">
            {marketplace ? 'From the marketplace' : 'Imported'}{e.publisher ? ` · published by ${e.publisher}` : ''}
            {e.signature_verified && e.signed_by
              ? ` · signed & verified (${e.signed_by})`
              : ' · unsigned'}
          </div>
        )}
        {isPublished && (
          <div className="ext-prov">
            Published to the marketplace as <code>{pub.namespace}/{e.key}</code> · v{pub.published_version}
            {pub.verified && <> · <span className="ok-text"><Icon.check size={13} weight="Bold" /> verified publisher</span></>}
            {pub.has_changes && (
              <> · <span style={{ color: 'var(--warn)' }}>
                {pub.version_is_new
                  ? `local v${pub.local_version} not pushed yet`
                  : 'local edits not pushed yet'}
              </span></>
            )}
          </div>
        )}
        {mkt?.yanked && (
          <div className="ext-prov" style={{ color: 'var(--warn)', display: 'inline-flex', alignItems: 'center', gap: 6 }}>
            <Icon.warn size={14} weight="Bold" /> Removed from the marketplace{mkt.gone ? '' : ' by the publisher'}. It keeps working, but won't get updates.
          </div>
        )}

        {(tools.length > 0 || commands.length > 0 || e.behavior) && (
          <div className="ext-block">
            <div className="ext-block-l">What it adds</div>
            <div className="ext-caps">
              {tools.map((t) => <span key={'t' + t} className="tag">{t}()</span>)}
              {commands.map((c) => <span key={'c' + c} className="tag">/{c}</span>)}
              {e.behavior && <Badge icon="chat-round-line">Shapes replies</Badge>}
            </div>
          </div>
        )}

        {perms.length > 0 && (
          <div className="ext-block">
            <div className="ext-block-l">Capabilities it uses</div>
            {/* The consent screen translates these same strings; the panel showed the raw
                keys — `model.generate`, `discord.send` — and made the operator recall what
                the install flow had just spelled out. */}
            <div className="ext-caps">{perms.map((p) => <span key={p} className="tag" title={p}>{permLabel(p)}</span>)}</div>
          </div>
        )}

        {fromElsewhere && ungranted.length > 0 && (
          <div className="ext-block">
            <div className="ext-block-l">Requested but not granted</div>
            <div className="ext-caps">{ungranted.map((p) => <span key={p} className="tag" style={{ opacity: 0.55 }}>{p}</span>)}</div>
          </div>
        )}
      </div>

      {e.settings_schema?.fields?.length > 0 && <SettingsForm key={e.key} extKey={e.key} schema={e.settings_schema} />}
      {/* The keys are the operator's, like the API keys page they'd otherwise be on. */}
      {props.isOperator && secretKeys.length > 0 && <ExtensionKeys key={e.key} fields={secretKeys} />}
    </>
  )
}

// An extension's manifest is whatever its code declared. One the panel can't render (a
// settings label that's an object, say) used to throw past it and take the whole Extensions
// page down, and since the rail opens on its first extension, every visit hit it again with
// no way left to turn the extension off. This keeps the rail up and, in the panel, the two
// controls that get rid of it: the enable toggle and, for the operator, Delete.
class ExtensionBoundary extends React.Component<
  { e: any; isOperator?: boolean; onToggle: (k: string, v: boolean) => void; onDeleted: () => void; children: ReactNode },
  { error: Error | null }
> {
  state: { error: Error | null } = { error: null }
  static getDerivedStateFromError(error: Error) { return { error } }
  componentDidCatch(error: Error) { console.error('[olisar] extension panel failed', error) }
  remove = async () => {
    const key = String(this.props.e.key)
    if (!(await confirmDialog({
      title: `Delete extension "${key}"?`,
      message: "This can't be undone.",
      confirmLabel: 'Delete',
      tone: 'danger',
      requirePhrase: { phrase: `delete ${key}` },
    }))) return
    try { await api.deleteAuthoring(key); this.props.onDeleted() }
    catch (err: any) { toast('Delete failed: ' + err.message, 'danger') }
  }
  render() {
    if (!this.state.error) return this.props.children
    const { e } = this.props
    const name = String(e.name || e.key)
    return (
      <div className="ext-detail-body">
        <div className="ext-dhead">
          <div className="grow"><div className="ext-dtitle">{name}</div></div>
          <div className="ext-dactions">
            {this.props.isOperator && e.editable && <button className="danger" onClick={this.remove}>Delete</button>}
            <Toggle value={!!e.enabled} onChange={(v) => this.props.onToggle(e.key, v)} ariaLabel={`Enable ${name}`} />
          </div>
        </div>
        <div className="ext-block">
          <div className="callout danger">
            <span className="ic"><Icon.warn size={17} weight="Bold" /></span>
            <div className="callout-body">This extension's details didn't load.</div>
          </div>
        </div>
      </div>
    )
  }
}

// The consent gate shared by file-import and marketplace-install: shows what the
// extension adds, its signature status, and the capabilities it requests; the operator
// grants a (possibly narrower) set. The server re-verifies and enforces granted ⊆ requested.
function ConsentModal(props: {
  preview: any
  busy: boolean
  err: string | null
  title: string
  subtitle: string
  onClose: () => void
  onInstall: (granted: string[]) => void
}) {
  const { preview } = props
  const titleId = useId()
  const reqPerms: string[] = preview?.requested_permissions ?? []
  // Host secrets (gemini/cloudflare/uex) are barred from installed (third-party) extensions
  // server-side — show them as unavailable and never grant them.
  const isHostSecret = (p: string) => p.startsWith('secret:')
  const [granted, setGranted] = useState<Set<string>>(() => new Set(reqPerms.filter((p) => !isHostSecret(p))))
  const [accepted, setAccepted] = useState(false)
  const sig = preview?.signature
  const blocked = preview.exists || preview.is_builtin_key || sig?.status === 'invalid'
  const risk = preview?.risk
  const togglePerm = (p: string) =>
    setGranted((s) => { const n = new Set(s); n.has(p) ? n.delete(p) : n.add(p); return n })

  return (
    <Modal className="import-modal" labelledBy={titleId} onClose={props.onClose} dismissable={!props.busy}>
        <button className="settings-close" onClick={props.onClose} aria-label="Close" title="Close"><CloseX size={16} /></button>
        <div className="settings-head"><h2 id={titleId}>{props.title}</h2><p>{props.subtitle}</p></div>

        <div className="import-review">
          <div className="import-title">{preview.name} <span className="import-ver">v{preview.version}</span></div>
          <div className="import-sub">
            <Badge icon="hashtag-circle">{preview.category}</Badge>
            <code>{preview.id}</code>
            {preview.author?.name && <span className="settings-muted">by {preview.author.name}</span>}
          </div>

          {sig && (
            <div className={'import-sig ' + sig.status}>
              {sig.status === 'valid'
                ? <>Signed &amp; verified · <code>{sig.fingerprint}</code></>
                : sig.status === 'invalid'
                  ? <>Signature invalid — this bundle may have been tampered with.</>
                  : <>Unsigned — its author and integrity can’t be verified.</>}
            </div>
          )}

          {preview.description && <div className="ext-desc" style={{ marginTop: 10 }}>{preview.description}</div>}

          {(preview.tools?.length > 0 || preview.commands?.length > 0 || preview.behavior) && (
            <>
              <div className="settings-subhead">What it adds</div>
              <div className="ext-caps">
                {(preview.tools || []).map((t: string) => <span key={'t' + t} className="tag">{t}()</span>)}
                {(preview.commands || []).map((c: string) => <span key={'c' + c} className="tag">/{c}</span>)}
                {preview.behavior && <Badge icon="chat-round-line">Shapes replies</Badge>}
              </div>
            </>
          )}

          {risk && (
            <>
              <div className="settings-subhead">Risk assessment</div>
              {risk.ok ? (
                <div className="risk-box">
                  <div className="risk-head">
                    <span className={'risk-score ' + riskClass(risk.score)}>{risk.score}<span className="risk-max">/100</span></span>
                    {risk.summary && <span className="risk-summary">{risk.summary}</span>}
                  </div>
                  {risk.bullets?.length > 0 && (
                    <ul className="risk-bullets">
                      {risk.bullets.map((b: string, i: number) => <li key={i}>{b}</li>)}
                    </ul>
                  )}
                </div>
              ) : (
                <div className="settings-muted">No automated risk review this time. Read the capabilities below carefully before installing.</div>
              )}
            </>
          )}

          <div className="settings-subhead">Capabilities to grant</div>
          {reqPerms.length === 0 ? (
            <div className="settings-muted">This extension requests no special capabilities.</div>
          ) : (
            <>
              <div className="import-perms">
                {reqPerms.map((p) => isHostSecret(p) ? (
                  <label key={p} className="import-perm" style={{ opacity: 0.55, cursor: 'default' }}>
                    <input type="checkbox" checked={false} disabled />
                    <span className="pl">{permLabel(p)} <span className="settings-muted">— host secret, not available to installed extensions</span></span>
                    <span className="pk">{p}</span>
                  </label>
                ) : (
                  <label key={p} className="import-perm">
                    <input type="checkbox" checked={granted.has(p)} onChange={() => togglePerm(p)} />
                    <span className="pl">{permLabel(p)}</span>
                    <span className="pk">{p}</span>
                  </label>
                ))}
              </div>
              <div className="import-warn">This runs someone else's code in your bot. Grant only what you trust. Anything you leave unchecked won't work for it.</div>
            </>
          )}

          {preview.exists && <div className="settings-err" style={{ marginTop: 14 }}>An extension named “{preview.id}” is already installed. Delete it first to reinstall.</div>}
          {preview.is_builtin_key && <div className="settings-err" style={{ marginTop: 14 }}>“{preview.id}” is a reserved built-in name and can’t be installed.</div>}
        </div>

        {props.err && <div className="settings-err" style={{ marginTop: 14 }}>{props.err}</div>}

        {!blocked && (
          <label className="import-accept">
            <input type="checkbox" checked={accepted} onChange={(e) => setAccepted(e.target.checked)} />
            <span>I understand this is third-party code and accept the risks of installing it.</span>
          </label>
        )}

        <div className="import-foot">
          <button className="ghost" onClick={props.onClose} disabled={props.busy}>Cancel</button>
          <button className="primary" onClick={() => props.onInstall(Array.from(granted))} disabled={props.busy || blocked || !accepted}>
            {props.busy ? 'Installing…' : granted.size ? `Install · grant ${granted.size}` : 'Install'}
          </button>
        </div>
    </Modal>
  )
}

function fileToB64(f: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const r = new FileReader()
    r.onload = () => resolve(String(r.result).split(',')[1] || '')
    r.onerror = () => reject(new Error('read failed'))
    r.readAsDataURL(f)
  })
}

// Report a marketplace extension: describe the problem, optionally attach files + bot logs.
// The report is emailed to the platform owner and shows up in the developer console.
function ReportModal(props: {
  target: { namespace: string; name: string; version?: string; id?: string }
  onClose: () => void
}) {
  const [desc, setDesc] = useState('')
  const [files, setFiles] = useState<{ name: string; type: string; content_b64: string }[]>([])
  const [logsAttached, setLogsAttached] = useState(false)
  const [logs, setLogs] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const [done, setDone] = useState(false)
  const fileRef = useRef<HTMLInputElement>(null)
  const titleId = useId()
  // A described-but-unsent report is work; Escape used to bin it silently.
  useDraft(() => !done && desc.trim() !== '')
  const guardedClose = async () => {
    if (!done && desc.trim()) {
      const ok = await confirmDialog({
        title: 'Discard this report?',
        message: 'You’ve described the problem but haven’t sent it yet.',
        confirmLabel: 'Discard', cancelLabel: 'Keep writing', tone: 'warning',
      })
      if (ok !== true) return
    }
    props.onClose()
  }

  const addFiles = async (list: FileList) => {
    setErr(null)
    const out = [...files]
    for (const f of Array.from(list)) {
      if (out.length >= 8) break
      if (f.size > 3_000_000) { setErr(`${f.name} is too large (max 3 MB each).`); continue }
      out.push({ name: f.name, type: f.type || 'application/octet-stream', content_b64: await fileToB64(f) })
    }
    setFiles(out)
  }
  const attachLogs = async () => {
    try { const d = await api.getLogs(800); setLogs((d.lines || []).join('\n')); setLogsAttached(true) }
    catch { setErr('Couldn’t read the bot logs.') }
  }
  const submit = async () => {
    if (!desc.trim()) { setErr('Please describe what happened.'); return }
    setBusy(true); setErr(null)
    try {
      await api.marketplaceReport({
        namespace: props.target.namespace, name: props.target.name, version: props.target.version,
        description: desc, logs: logsAttached ? logs : '', attachments: files,
      })
      setDone(true)
    } catch (e: any) { setErr(e.message); setBusy(false) }
  }

  return (
    <Modal className="import-modal" labelledBy={titleId} onClose={guardedClose} dismissable={!busy}>
        <button className="settings-close" onClick={guardedClose} aria-label="Close" title="Close"><CloseX size={16} /></button>
        <div className="settings-head">
          <h2 id={titleId}>Report extension</h2>
          <p>{props.target.id || `${props.target.namespace}/${props.target.name}`}</p>
        </div>
        {done ? (
          <>
            <div className="import-review"><div className="settings-muted">Thanks — your report was sent to the Olisar team.</div></div>
            <div className="import-foot"><button className="primary" onClick={props.onClose}>Done</button></div>
          </>
        ) : (
          <>
            <div className="import-review">
              <div className="settings-subhead">What went wrong?</div>
              <Area
                value={desc} onChange={setDesc} rows={5}
                placeholder="What the extension did, when, and why it concerned you."
              />
              <div className="settings-subhead">Evidence (optional)</div>
              <div className="report-attach">
                <button className="ghost" onClick={() => fileRef.current?.click()}>
                  <Icon.add size={14} /> Add attachments
                </button>
                <button className={'ghost' + (logsAttached ? ' on' : '')} onClick={attachLogs}>
                  <Icon.docs size={14} /> {logsAttached ? 'Bot logs attached' : 'Add bot logs'}
                </button>
              </div>
              {files.length > 0 && (
                <div className="report-files">
                  {files.map((f, i) => (
                    <span key={i} className="tag">
                      {f.name}
                      <button className="tag-x" onClick={() => setFiles(files.filter((_, j) => j !== i))} aria-label="Remove" title="Remove"><CloseX size={11} /></button>
                    </span>
                  ))}
                </div>
              )}
              <input
                ref={fileRef} type="file" multiple style={{ display: 'none' }}
                onChange={(ev) => { if (ev.target.files) addFiles(ev.target.files); ev.target.value = '' }}
              />
            </div>
            {err && <div className="settings-err" style={{ marginTop: 14 }}>{err}</div>}
            <div className="import-foot">
              <button className="ghost" onClick={props.onClose} disabled={busy}>Cancel</button>
              <button className="primary" onClick={submit} disabled={busy || !desc.trim()}>
                {busy ? 'Sending…' : 'Send report'}
              </button>
            </div>
          </>
        )}
    </Modal>
  )
}

// A circular risk gauge. While `scanning`, an indeterminate sweep rotates the ring; once a
// score lands, an arc sweeps to it (synced with the counting number), colour-graded by band,
// (no threshold tick — the band colour + score carry the verdict).
function RiskMeter({ score, band, scanning }: { score: number; band: string; scanning?: boolean }) {
  const [shown, setShown] = useState(0)
  useEffect(() => {
    if (scanning) return
    const reduce = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
    if (reduce) { setShown(score); return }
    let raf = 0
    const start = performance.now()
    const tick = (t: number) => {
      const p = Math.min(1, (t - start) / 1100)
      setShown(Math.round(score * (1 - Math.pow(1 - p, 3)))) // easeOutCubic
      if (p < 1) raf = requestAnimationFrame(tick)
    }
    raf = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(raf)
  }, [score, scanning])
  const R = 80
  return (
    <div className={'riskmeter ' + (scanning ? 'scanning' : band)}>
      <svg viewBox="0 0 200 200" className="riskmeter-svg">
        <circle className="rm-track" cx={100} cy={100} r={R} pathLength={100} />
        {scanning ? (
          <circle className="rm-sweep" cx={100} cy={100} r={R} pathLength={100} />
        ) : (
          <circle className="rm-arc" cx={100} cy={100} r={R} pathLength={100} style={{ strokeDasharray: `${shown} 100` }} />
        )}
      </svg>
      <div className="riskmeter-center">
        {scanning ? (
          <div className="rm-scanning">SCANNING…</div>
        ) : (
          <>
            <div className="rm-score">{shown}</div>
            <div className="rm-of">/ 100</div>
            <div className="rm-label">RISK</div>
          </>
        )}
      </div>
    </div>
  )
}

// Render a plain string with inline `code` spans turned into <code> (used by the security
// review callouts and the docs TOC).
function inlineCode(text: string) {
  return text.split('`').map((seg, i) => (i % 2 === 1 ? <code key={i}>{seg}</code> : seg))
}

// The publish flow's modal: first a security-scan screen, then it becomes the verdict —
// either a BLOCKED readout (with reasons) or a PASSED card with a Publish button. Same size
// throughout, so the scan animation morphs into the result in place. Confirming Publish closes
// this modal at once; the publish itself runs behind a sticky toast carrying Stop, so the modal
// never has to sit there un-dismissable while the server re-reviews.
function PublishReviewModal(props: {
  subject: string; result: any;
  onPublish: () => void; onClose: () => void;
}) {
  const r = props.result
  const titleId = useId()
  if (!r) {
    return (
      <Modal className="deny-modal scan" labelledBy={titleId} onClose={props.onClose}>
          <button className="settings-close" onClick={props.onClose} aria-label="Close" title="Close"><CloseX size={16} /></button>
          <h2 className="deny-title" id={titleId}>Security review</h2>
          <div className="deny-sub">{props.subject}</div>
          <RiskMeter score={0} band="ok" scanning />
          <div className="deny-verdict" style={{ textAlign: 'center' }}>Checking the source for risky behavior…</div>
      </Modal>
    )
  }
  const score = Number(r.risk_score ?? 0)
  const threshold = Number(r.threshold ?? 70)
  const bullets: string[] = r.bullets || []
  const blocked = !!r.blocked
  // No score came back (e.g. the AI review quota is exhausted). Publishing fails closed
  // server-side, so the modal must not offer a Publish button here either.
  const unavailable = !blocked && r.review_available === false
  const band = score >= 70 ? 'danger' : score >= 31 ? 'warn' : 'ok'
  // Callout tone tracks the risk band (a block is never shown green); the matching
  // leading icon: a check when clean, otherwise the warning glyph.
  const passTone = band === 'ok' ? 'tip' : band === 'warn' ? 'warning' : 'danger'
  const tone = blocked ? band : unavailable ? 'warn' : 'pass ' + band
  const title = blocked ? 'Publish blocked' : unavailable ? 'Review unavailable' : 'Review passed'
  // The verdict laid out two-up — meter + description on the left, callout cards on the
  // right — except the unavailable state, which has no score so stays single-column.
  const blockCallout = (text: string, key?: number) => (
    <div key={key} className={'callout ' + (band === 'danger' ? 'danger' : 'warning')}>
      <span className="ic"><Icon.warn size={17} weight="Bold" /></span>
      <div className="callout-body">{inlineCode(text)}</div>
    </div>
  )
  return (
    <Modal className={'deny-modal ' + (unavailable ? '' : 'split ') + tone} labelledBy={titleId}
      onClose={props.onClose}>
        <button className="settings-close" onClick={props.onClose} aria-label="Close" title="Close"><CloseX size={16} /></button>
        <h2 className="deny-title" id={titleId}>{title}</h2>
        <div className="deny-sub">{props.subject}</div>

        {unavailable ? (
          <div className="callout warning">
            <span className="ic"><Icon.warn size={17} weight="Bold" /></span>
            <div className="callout-body">
              {inlineCode(r.message || 'The security review couldn’t run, so publishing is blocked. Try again later.')}
            </div>
          </div>
        ) : (
          <div className="deny-body">
            <div className="deny-side">
              <RiskMeter score={score} band={band} />
              <div className="deny-verdict">
                {blocked
                  ? <>Scored <b>{score}</b> — over your block threshold of <b>{threshold}</b>.</>
                  : <>Scored <b>{score}</b> — under your threshold of <b>{threshold}</b>.</>}
              </div>
            </div>
            <div className="deny-callouts">
              {blocked
                ? (bullets.length > 0
                  ? bullets.map((b, i) => blockCallout(b, i))
                  : blockCallout(r.summary || 'The security review flagged concerns in the source.'))
                : (
                  <div className={'callout ' + passTone}>
                    <span className="ic">{band === 'ok' ? <Icon.check size={17} weight="Bold" /> : <Icon.warn size={17} weight="Bold" />}</span>
                    <div className="callout-body">{inlineCode(r.summary || 'No major concerns found.')}</div>
                  </div>
                )}
            </div>
          </div>
        )}

        <div className="deny-foot">
          {blocked || unavailable ? (
            <button className="primary" onClick={props.onClose}>{unavailable ? 'Close' : 'Got it'}</button>
          ) : (
            <>
              <button className="ghost" onClick={props.onClose}>Cancel</button>
              <button className="primary" onClick={props.onPublish}>Publish</button>
            </>
          )}
        </div>
    </Modal>
  )
}

// Import an .olx file: pick → preview → the shared consent gate → install.
function ImportDialog(props: { onClose: () => void; onImported: (key: string) => void }) {
  const [bundle, setBundle] = useState<any>(null)
  const [preview, setPreview] = useState<any>(null)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const fileRef = useRef<HTMLInputElement>(null)
  const titleId = useId()

  const onFile = async (file: File) => {
    setErr(null); setBusy(true)
    try {
      let data: any
      try { data = JSON.parse(await file.text()) } catch { throw new Error('That file isn’t a valid .olx (not JSON).') }
      const p = await api.importPreview(data)
      setBundle(data); setPreview(p)
    } catch (e: any) { setErr(e.message) } finally { setBusy(false) }
  }
  const install = async (granted: string[]) => {
    setBusy(true); setErr(null)
    try { const r = await api.importAuthoring(bundle, granted); toast('Extension imported', 'success'); props.onImported(r.key) }
    catch (e: any) { setErr(e.message); setBusy(false) }
  }

  if (preview) {
    return (
      <ConsentModal
        preview={preview} busy={busy} err={err}
        title="Import extension" subtitle="Review what it adds and what it can access before granting."
        onClose={props.onClose} onInstall={install}
      />
    )
  }
  return (
    <Modal className="import-modal" labelledBy={titleId} onClose={props.onClose} dismissable={!busy}>
        <button className="settings-close" onClick={props.onClose} aria-label="Close" title="Close"><CloseX size={16} /></button>
        <div className="settings-head">
          <h2 id={titleId}>Import extension</h2>
          <p>Install an <code>.olx</code> bundle exported from Olisar.</p>
        </div>
        <div className="import-drop">
          <div className="settings-muted">Choose a <code>.olx</code> file.</div>
          <button className="primary" style={{ marginTop: 14 }} onClick={() => fileRef.current?.click()} disabled={busy}>
            {busy ? 'Reading…' : 'Choose .olx file…'}
          </button>
        </div>
        {err && <div className="settings-err" style={{ marginTop: 14 }}>{err}</div>}
        <input
          ref={fileRef} type="file" accept=".olx,application/json" style={{ display: 'none' }}
          aria-label="Choose an .olx file"
          onChange={(ev) => { const f = ev.target.files?.[0]; if (f) onFile(f); ev.target.value = '' }}
        />
    </Modal>
  )
}

// Browse the marketplace registry and install via the shared consent flow. The bot
// proxies to the registry and re-verifies every bundle locally before installing.
function Marketplace(props: { onBack: () => void; onInstalled: (key: string) => void }) {
  const [q, setQ] = useState('')
  const [results, setResults] = useState<any[]>([])
  const [loading, setLoading] = useState(true)
  const [err, setErr] = useState<string | null>(null)
  const [sel, setSel] = useState<any>(null)
  const [preview, setPreview] = useState<any>(null)
  const [busy, setBusy] = useState(false)
  const [perr, setPerr] = useState<string | null>(null)
  const [pubInfo, setPubInfo] = useState<any>(null)
  const [report, setReport] = useState<any>(null)

  const runSearch = async () => {
    setLoading(true); setErr(null)
    try { const d = await api.marketplaceSearch(q); setResults(d.results || []) }
    catch (e: any) { setErr(e.message) } finally { setLoading(false) }
  }
  useEffect(() => { runSearch(); api.marketplacePublisher().then(setPubInfo).catch(() => {}) }, []) // initial load

  // Verification runs on the registry, in a browser: open its Discord sign-in, then check back
  // until the registry counts this publisher as verified (its link lasts 10 minutes).
  const [verifying, setVerifying] = useState(false)
  usePoll(async () => {
    const info = await api.marketplacePublisher()
    setPubInfo(info)
    if (info?.verified) {
      setVerifying(false)
      toast('Verified with Discord. Your published extensions now show a verified badge.', 'success')
    }
  }, 3000, verifying)
  useEffect(() => {
    if (!verifying) return
    const t = window.setTimeout(() => setVerifying(false), 10 * 60 * 1000)
    return () => window.clearTimeout(t)
  }, [verifying])
  const verify = async () => {
    try {
      const { url } = await api.marketplaceVerifyStart()
      window.open(url, '_blank', 'noopener')
      setVerifying(true)
    } catch (e: any) {
      toast(e?.message || 'Couldn’t start Discord verification', 'danger')
    }
  }

  const openInstall = async (item: any) => {
    setSel(item); setPreview(null); setPerr(null); setBusy(true)
    try {
      const p = await api.marketplaceInstallPreview({ namespace: item.namespace, name: item.name, version: item.version })
      setPreview(p)
    } catch (e: any) { setPerr(e.message); setSel(null); toast('Couldn’t load: ' + e.message, 'danger') } finally { setBusy(false) }
  }
  const doInstall = async (granted: string[]) => {
    if (!sel) return
    setBusy(true); setPerr(null)
    try {
      const r = await api.marketplaceInstall({ namespace: sel.namespace, name: sel.name, version: sel.version, granted_permissions: granted })
      toast('Extension installed', 'success')
      props.onInstalled(r.key)
    } catch (e: any) { setPerr(e.message); setBusy(false) }
  }
  const doYank = async (item: any) => {
    if (!(await confirmDialog({
      title: `Yank ${item.id}?`,
      message: "It'll stop appearing in the marketplace for everyone.",
      confirmLabel: 'Yank',
      tone: 'danger',
      requirePhrase: { phrase: `yank ${item.id}` },
    }))) return
    try { await api.marketplaceYank(item.name); await runSearch() }  // whole extension, all versions
    catch (e: any) { toast('Yank failed: ' + e.message, 'danger') }
  }
  const changeHandle = async () => {
    const h = (await promptDialog({
      title: 'Change publisher handle',
      message: 'Your new namespace in the marketplace: 2 to 64 characters, a-z 0-9 _ -. Verification carries over.',
      prompt: { defaultValue: pubInfo?.handle || '', placeholder: 'handle' },
      confirmLabel: 'Change handle',
    }))?.trim()
    if (!h || h === pubInfo?.handle) return
    try { await api.marketplaceRegister(h); setPubInfo(await api.marketplacePublisher()); await runSearch() }
    catch (e: any) { toast('Couldn’t change handle: ' + e.message, 'danger') }
  }

  return (
    <>
      <div className="mkt-head">
        <button className="ghost" onClick={props.onBack}><Icon.arrowLeft size={15} /> Back</button>
        <form className="mkt-search" onSubmit={(e) => { e.preventDefault(); runSearch() }}>
          <Text value={q} onChange={setQ} placeholder="Search the marketplace…" ariaLabel="Search the marketplace" />
          <button type="submit">Search</button>
        </form>
      </div>

      {pubInfo?.registered && (
        <div className="mkt-pubbar">
          <span>Publishing as <code>{pubInfo.handle}</code></span>
          {pubInfo.verified
            ? <Badge tone="success" icon="verified-check">Discord-verified</Badge>
            : <button className="ghost" onClick={verify}>
                {verifying ? <><span className="spinner" /> Finish in your browser</> : 'Verify with Discord'}
              </button>}
          <span className="grow" />
          <button className="ghost" onClick={changeHandle}>Change handle</button>
        </div>
      )}

      {loading ? <Spinner /> : err ? (
        <div className="settings-err" role="alert">{err}</div>
      ) : results.length === 0 ? (
        <div className="ext-overview"><div>No extensions found.</div></div>
      ) : (
        // A list, like Members: a grid of twelve boxed cards was twelve more borders around
        // what is really a name, a line of description and an Install button.
        <div className="mkt-list">
          {results.map((r) => (
            <div key={r.id} className="mkt-row">
              <div className="mkt-main">
                <div className="mkt-titleline">
                  <span className="mkt-name">{r.name}</span>
                  <span className="import-ver">v{r.version}</span>
                  <Badge icon="hashtag-circle">{r.category}</Badge>
                  {r.publisher_verified
                    ? <Badge tone="success" icon="verified-check">{r.publisher}</Badge>
                    : <Badge icon="user-circle">{r.publisher || 'Unknown publisher'}</Badge>}
                </div>
                {r.description && <div className="mkt-desc">{r.description}</div>}
                {r.permissions?.length > 0 && (
                  <div className="mkt-perms">{r.permissions.map((p: string) => <span key={p} className="tag">{p}</span>)}</div>
                )}
              </div>
              <div className="mkt-card-foot">
                <button className="danger icon-btn sm" data-tip="Report this extension" onClick={() => setReport(r)} aria-label="Report"><Icon.flag size={15} /></button>
                {pubInfo?.handle && r.publisher === pubInfo.handle && (
                  <button className="danger" onClick={() => doYank(r)}>Yank</button>
                )}
                {/* Not primary: a grid of twelve cards was a grid of twelve primaries, and
                    the page lost its one loudest control. Install here opens the consent
                    screen — the primary lives there, on the button that actually installs. */}
                {/* Opening the consent screen runs this bot's own risk review first, which
                    takes a few seconds the first time; say so rather than sit disabled. */}
                <button onClick={() => openInstall(r)} disabled={busy && sel?.id === r.id}>
                  {busy && sel?.id === r.id && !preview ? <><span className="spinner" /> Reviewing…</> : 'Install'}
                </button>
              </div>
            </div>
          ))}
        </div>
      )}

      {sel && preview && (
        <ConsentModal
          preview={preview} busy={busy} err={perr}
          title="Install from marketplace" subtitle="Review what it adds and what it can access before granting."
          onClose={() => { setSel(null); setPreview(null); setPerr(null) }} onInstall={doInstall}
        />
      )}

      {report && <ReportModal target={report} onClose={() => setReport(null)} />}
    </>
  )
}

// The code editor ("Build" mode) is heavy (Monaco) and operator-only, so it loads only
// when an operator drills in to create or edit an extension.
const ExtensionEditor = lazyPage(() => import('./authoring'))

export function Extensions(props: { isOperator?: boolean } = {}) {
  const ed = useEditable<any[]>(api.getExtensions)
  const [view, setView] = useState<'catalog' | 'editor' | 'marketplace'>('catalog')
  const [editKey, setEditKey] = useState<string | null>(null)
  const [selKey, setSelKey] = useState<string | null>(null)
  const [q, setQ] = useState('')
  const [filter, setFilter] = useState<'all' | 'on' | 'custom'>('all')
  const [importing, setImporting] = useState(false)
  const [mktStatus, setMktStatus] = useState<Record<string, any>>({})
  const [pubStatus, setPubStatus] = useState<Record<string, any>>({})
  const [updKey, setUpdKey] = useState<string | null>(null)
  const [updPreview, setUpdPreview] = useState<any>(null)
  const [updBusy, setUpdBusy] = useState(false)
  const [updErr, setUpdErr] = useState<string | null>(null)
  // Per-marketplace-extension update/yank status, and per-authored-extension publish
  // status (is it live, are there unpushed local changes). Fetched once; few extensions.
  const reloadPubStatus = () => { api.marketplacePublished().then(setPubStatus).catch(() => {}) }
  // A yanked/removed marketplace extension is kept server-side as an imported one: it loses
  // the Marketplace label but stays untrusted third-party code, under the same limits as any
  // import. When that happens, drop its stale marketplace status and refresh the catalog +
  // publish status so the change shows.
  const reloadMktStatus = () => api.marketplaceInstalled().then((s: Record<string, any>) => {
    const detached = Object.keys(s).filter((k) => s[k]?.detached)
    if (detached.length) {
      const cleaned = { ...s }; detached.forEach((k) => delete cleaned[k])
      setMktStatus(cleaned); ed.reload(); reloadPubStatus()
    } else {
      setMktStatus(s)
    }
  }).catch(() => {})
  useEffect(() => { reloadMktStatus(); reloadPubStatus() }, [])
  const saver = useSaver(async () => {
    const orig = new Map((ed.baseline() ?? []).map((e: any) => [e.key, e.enabled]))
    const changed = (ed.data ?? []).filter((e) => e.enabled !== orig.get(e.key))
    await Promise.all(changed.map((e) => api.putExtension({ key: e.key, enabled: e.enabled })))
    ed.markSaved()
  })
  const toggle = (key: string, v: boolean) =>
    ed.setData((prev: any[] | null) => (prev ?? []).map((e) => (e.key === key ? { ...e, enabled: v } : e)))
  // Leaving the catalog for the marketplace or the editor unmounts the SaveDock along with
  // the view, and coming back calls `ed.reload()`, which re-seeds the baseline from the
  // server — so pending enable/disable toggles were destroyed silently and the bar that had
  // said "You have unsaved changes." vanished with them. Every other route out of a dirty
  // page in this console asks first; these three didn't.
  //
  // Guarding on the way *out* also fixes the editor's Back prompt, which reads the module-wide
  // dirty registry: with the catalog left clean, the only draft it can be describing is the
  // source, which is what its wording claims.
  const leaveCatalog = async (): Promise<boolean> => {
    if (!ed.dirty) return true
    const r = await confirmDialog({
      title: 'You have unsaved changes',
      message: 'Extensions you enabled or disabled here haven’t been saved yet.',
      confirmLabel: 'Discard',
      cancelLabel: 'Keep editing',
      tone: 'warning',
    })
    return r === true
  }
  const openEditor = async (key: string | null) => {
    if (!(await leaveCatalog())) return
    setEditKey(key); setView('editor')
  }
  const startUpdate = async (key: string) => {
    setUpdErr(null); setUpdPreview(null); setUpdKey(key)
    try { setUpdPreview(await api.marketplaceUpdatePreview(key)) }
    catch (e: any) { setUpdKey(null); toast('Update check failed: ' + e.message, 'danger') }
  }
  const applyUpdate = async (granted: string[]) => {
    if (!updKey) return
    setUpdBusy(true); setUpdErr(null)
    try {
      await api.marketplaceUpdate(updKey, granted)
      setUpdKey(null); setUpdPreview(null); setUpdBusy(false)
      ed.reload(); reloadMktStatus()
    } catch (e: any) { setUpdErr(e.message); setUpdBusy(false) }
  }

  // ── Build mode: the focused code editor (drill-in) ──
  if (view === 'editor') {
    return (
      <Suspense fallback={<Spinner />}>
        {/* The editor registers a dirty guard, and it covers tab switch, server switch and
            window close — but not this button, which is the one an operator actually uses to
            leave. Hand-written source is, in the editor's own words, the costliest thing in
            the console to lose. Same three-way prompt the shell uses. */}
        <ExtensionEditor
          editKey={editKey}
          onBack={async () => {
            if (hasUnsavedChanges()) {
              const r = await confirmDialog({
                title: 'You have unsaved changes',
                message: 'This extension’s source has edits that were never saved.',
                confirmLabel: 'Discard',
                cancelLabel: 'Keep editing',
                tone: 'warning',
              })
              if (r !== true) return
            }
            setView('catalog'); ed.reload(); reloadPubStatus()
          }}
          onChanged={ed.reload}
        />
      </Suspense>
    )
  }
  // ── Marketplace mode: browse the registry and install ──
  if (view === 'marketplace') {
    return (
      <Marketplace
        onBack={() => { setView('catalog'); ed.reload() }}
        onInstalled={(key) => { setView('catalog'); setSelKey(key); ed.reload() }}
      />
    )
  }
  if (ed.loading || ed.error) return <Loading of={ed} what="your extensions" />

  // ── Catalog mode: a searchable rail + a rich detail panel ──
  const rows = ed.data ?? []
  const ql = q.trim().toLowerCase()
  const match = (e: any) =>
    (filter === 'all' || (filter === 'on' && e.enabled) || (filter === 'custom' && e.editable)) &&
    (!ql || e.name.toLowerCase().includes(ql) || (e.description || '').toLowerCase().includes(ql))
  const shown = rows.filter(match)
  // Group every extension (built-in, custom, marketplace) under its own category, adding a
  // group for any category present. Sorted A→Z with the catch-all "General" last.
  const catOf = (e: any) => e.category || 'General'
  const cats = Array.from(new Set(shown.map(catOf))).sort((a, b) =>
    a === b ? 0 : a === 'General' ? 1 : b === 'General' ? -1 : a.localeCompare(b))
  const effective = shown.find((e) => e.key === selKey) ?? shown[0] ?? null
  const enabledCount = rows.filter((e) => e.enabled).length
  const customCount = rows.filter((e) => e.editable).length

  const railItem = (e: any) => (
    <button
      key={e.key}
      className={'ext-item' + (e.enabled ? ' on' : '') + (effective?.key === e.key ? ' active' : '')}
      // Which row the detail pane is showing was carried by a CSS class alone, so six
      // buttons announced identically. `.on` is a green dot with no text equivalent, which
      // is meaning in colour only — the state goes in the accessible name instead.
      aria-current={effective?.key === e.key ? 'true' : undefined}
      onClick={() => setSelKey(e.key)}
    >
      <span className="dot" />
      <span className="nm">{e.name}</span>
      <span className="visually-hidden">{e.enabled ? '— enabled' : '— disabled'}</span>
      {mktStatus[e.key]?.update_available && <span className="cust" style={{ color: 'var(--accent)' }} role="img" aria-label="Update available" data-tip="Update available"><Icon.update size={13} /></span>}
      {mktStatus[e.key]?.yanked && <span className="cust" style={{ color: 'var(--warn)' }} role="img" aria-label="Removed from marketplace" data-tip="Removed from marketplace"><Icon.warn size={13} /></span>}
      {pubStatus[e.key]?.has_changes && <span className="dot" style={{ background: 'var(--warn)', boxShadow: 'none' }} role="img" aria-label="Unpublished changes" data-tip="Unpublished changes" />}
      {e.editable && <span className="cust">{e.origin === 'marketplace' ? 'Market' : 'Custom'}</span>}
    </button>
  )

  return (
    <>
      <div className="head-row">
        <PageHead icon="extensions" title="Extensions" doc="extensions" sub="Optional packages of extra features." />
        {props.isOperator && (
          <div className="head-actions">
            <button className="ghost" onClick={async () => { if (await leaveCatalog()) setView('marketplace') }}>Marketplace</button>
            <button className="ghost icon-btn" onClick={() => setImporting(true)} data-tip="Import .olx" aria-label="Import .olx"><Icon.download size={16} /></button>
            <button className="primary" onClick={() => void openEditor(null)}><Icon.add size={14} /> New extension</button>
          </div>
        )}
      </div>

      {importing && (
        <ImportDialog
          onClose={() => setImporting(false)}
          onImported={(key) => { setImporting(false); setSelKey(key); ed.reload() }}
        />
      )}

      {updKey && updPreview && (
        <ConsentModal
          preview={updPreview} busy={updBusy} err={updErr}
          title={`Update ${updPreview.name}`}
          subtitle={`Updating ${updPreview.from_version ?? ''} → ${updPreview.to_version ?? ''}. Re-check what it can access before granting.`}
          onClose={() => { setUpdKey(null); setUpdPreview(null); setUpdErr(null) }}
          onInstall={applyUpdate}
        />
      )}

      <div className="ext-wrap">
        <aside className="ext-rail">
          <div className="ext-rail-head"><Text value={q} onChange={setQ} placeholder="Search extensions…" ariaLabel="Search extensions" /></div>
          <Segmented className="ext-seg" ariaLabel="Filter extensions" value={filter} onChange={setFilter}
            options={[
              { value: 'all' as const, label: 'All' },
              { value: 'on' as const, label: 'Enabled' },
              { value: 'custom' as const, label: 'Custom' },
            ]} />
          <div className="ext-list">
            {shown.length === 0 && <div className="ext-empty-rail">No extensions match.</div>}
            {cats.map((cat) => (
              <div key={cat}>
                <div className="ext-glabel">{cat}</div>
                {shown.filter((e) => catOf(e) === cat).map(railItem)}
              </div>
            ))}
          </div>
        </aside>

        <section className="ext-detail">
          {effective ? (
            <ExtensionBoundary key={effective.key} e={effective} isOperator={props.isOperator} onToggle={toggle} onDeleted={() => { setSelKey(null); ed.reload() }}>
              <ExtensionDetail e={effective} isOperator={props.isOperator} onToggle={toggle} onEdit={openEditor} onUpdate={startUpdate} mkt={mktStatus[effective.key]} pub={pubStatus[effective.key]} onPublished={reloadPubStatus} />
            </ExtensionBoundary>
          ) : (
            <div className="ext-overview">
              <div className="ext-stats">
                <div className="ext-stat"><div className="n">{rows.length}</div><div className="l">Available</div></div>
                <div className="ext-stat"><div className="n">{enabledCount}</div><div className="l">Enabled</div></div>
                <div className="ext-stat"><div className="n">{customCount}</div><div className="l">Custom</div></div>
              </div>
              <div>Select an extension to see what it does{props.isOperator ? ', or create your own.' : '.'}</div>
            </div>
          )}
        </section>
      </div>

      <SaveDock dirty={ed.dirty} saver={saver} onReset={ed.reset} onUndo={undoOf(ed, saver)} />
    </>
  )
}

// Install-wide keys an extension reads through `host.secret`, shown on that extension's page
// rather than the API keys page, since nobody without the extension needs them. Stored with
// the other keys (one per install, never shown again), not in the extension's own settings:
// those are per server, returned as typed, and written to the audit log.
const EXTENSION_KEYS: Record<string, { label: string; desc: ReactNode; example: string }> = {
  uex_api_key: {
    label: 'UEX API token',
    desc: <>Optional. Raises UEX’s rate limits. Register an app at <a href="https://uexcorp.uk/api" target="_blank" rel="noreferrer">uexcorp.uk → API</a> to get one.</>,
    example: 'uex token',
  },
}

function ExtensionKeys(props: { fields: string[] }) {
  const keys = useAsync<Record<string, KeyStatus>>(api.getKeys)
  const [edits, setEdits] = useState<Record<string, string>>({})
  const saver = useSaver(async () => {
    const body: Record<string, string> = {}
    for (const [k, v] of Object.entries(edits)) if (v.trim()) body[k] = v.trim()
    await api.putKeys(body)
    setEdits({})
    keys.reload()
  })
  useDirtyGuard(() => Object.values(edits).some((v) => v.trim() !== ''))
  if (keys.loading || keys.error || !keys.data) return <Section title="Keys"><Loading of={keys} what="the key status" /></Section>
  const data = keys.data
  return (
    <Section title="Keys">
      {props.fields.map((f) => (
        <KeyField
          key={f}
          fieldKey={f}
          label={EXTENSION_KEYS[f].label}
          desc={EXTENSION_KEYS[f].desc}
          status={data[f] ?? { dashboard: false, env: false }}
          value={edits[f] ?? (data[f]?.value ?? '')}
          example={EXTENSION_KEYS[f].example}
          onChange={(v) => setEdits((e) => ({ ...e, [f]: v }))}
          onClear={async () => { if (await removeKey(f, EXTENSION_KEYS[f].label)) keys.reload() }}
        />
      ))}
      <SaveBar saver={saver} label="Save key" variant="secondary" />
    </Section>
  )
}
